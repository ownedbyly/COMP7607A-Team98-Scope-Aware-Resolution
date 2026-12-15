"""Standard-library, local-only Ollama client. Never pulls a model or sends email."""

import hashlib
import json
import math
import os
import platform
import time
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import ProxyHandler, Request, build_opener


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def strict_json(text):
    def invalid(value):
        raise ValueError(f"non-finite JSON: {value}")
    def finite(value):
        result = float(value)
        return result if math.isfinite(result) else invalid(value)
    return json.loads(text, object_pairs_hook=_unique, parse_constant=invalid, parse_float=finite)


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode()).hexdigest()


def hardware_info():
    info = {"os": platform.platform(), "python": platform.python_version(),
            "logical_processors": os.cpu_count(), "cpu": platform.processor(),
            "ram_bytes": None, "gpu": None,
            "gpu_note": "Not independently queried; /api/ps records model placement if available."}
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                               r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                info["cpu"] = winreg.QueryValueEx(key, "ProcessorNameString")[0]
            import ctypes
            class Memory(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                    (name, ctypes.c_ulonglong) for name in
                    ("physical", "available", "pagefile", "available_pagefile", "virtual",
                     "available_virtual", "extended")]
            memory = Memory()
            memory.length = ctypes.sizeof(memory)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)):
                info["ram_bytes"] = memory.physical
        except (OSError, AttributeError):
            pass
    return info


class ModelError(RuntimeError):
    pass


class OllamaClient:
    def __init__(self, config, record_call=None):
        parsed = urlparse(config["base_url"])
        if (parsed.scheme != "http" or parsed.hostname not in ("localhost", "127.0.0.1", "::1")
                or parsed.username or parsed.password or parsed.path not in ("", "/")
                or parsed.query or parsed.fragment):
            raise ValueError("Only a local HTTP Ollama endpoint is allowed")
        self.config = config
        self.base_url = config["base_url"].rstrip("/")
        self.record_call = record_call or (lambda record: None)
        self.opener = build_opener(ProxyHandler({}))

    def request(self, path, payload=None, timeout=None):
        request = Request(self.base_url + path,
                          data=None if payload is None else json.dumps(payload).encode(),
                          headers={"Content-Type": "application/json"},
                          method="GET" if payload is None else "POST")
        with self.opener.open(request, timeout=timeout or self.config["timeout_seconds"]) as reply:
            result = strict_json(reply.read().decode("utf-8"))
        if not isinstance(result, dict) or result.get("error"):
            raise ModelError(f"Unexpected Ollama response: {result!r}")
        return result

    def chat(self, messages, schema, stage, episode_id=None, condition=None, num_predict=None):
        options = dict(self.config["options"])
        if num_predict is not None:
            options["num_predict"] = num_predict
        payload = {"model": self.config["model"], "messages": messages,
                   "stream": False, "format": schema, "options": options,
                   "keep_alive": self.config["keep_alive"]}
        record = {"record_type": "model_call", "stage": stage, "episode_id": episode_id,
                  "condition": condition, "started_at": utc_now(), "request": payload,
                  "request_sha256": fingerprint(payload)}
        start = time.perf_counter()
        try:
            response = self.request("/api/chat", payload)
            record.update(response=response)
            if response.get("done") is not True or response.get("done_reason") == "length":
                raise ModelError("Ollama response incomplete or generation budget exhausted")
            message = response.get("message")
            content = message.get("content") if isinstance(message, dict) else None
            if not isinstance(content, str) or not content.strip():
                raise ModelError("Ollama response has no string message.content")
            record.update(status="completed")
        except (OSError, URLError, HTTPError, ValueError, ModelError) as exc:
            record.update(status="failed", error=f"{type(exc).__name__}: {exc}")
            raise ModelError(record["error"]) from exc
        finally:
            record["latency_seconds"] = time.perf_counter() - start
            # Persist the original response BEFORE any parsing/scoring.
            self.record_call(record)
        return content

    def preflight(self):
        result = {"record_type": "preflight", "started_at": utc_now(),
                  "model_requested": self.config["model"], "base_url": self.base_url,
                  "hardware": hardware_info(), "checks": [], "status": "blocked"}
        try:
            version = self.request("/api/version", timeout=10)
            result["ollama_version"] = version
            result["checks"].append({"name": "reachable", "status": "passed", "response": version})
            tags = self.request("/api/tags", timeout=10)
            result["tags"] = tags
            installed = next((m for m in tags.get("models", [])
                              if self.config["model"] in (m.get("name"), m.get("model"))), None)
            if installed is None:
                raise ModelError(f"Required model {self.config['model']} is not installed; no download attempted")
            result["model_metadata"] = installed
            result["model_details"] = self.request("/api/show", {"model": self.config["model"]})
            schema = {"type": "object", "properties": {"ok": {"type": "boolean"}},
                      "required": ["ok"], "additionalProperties": False}
            content = self.chat([{"role": "user", "content": 'Return exactly {"ok":true}.'}],
                                schema, "preflight", num_predict=32)
            value = strict_json(content)
            if not isinstance(value, dict) or set(value) != {"ok"} or value["ok"] is not True:
                raise ModelError(f"Structured response check failed: {content!r}")
            result["checks"].append({"name": "structured_response", "status": "passed", "content": content})
            result["running_models"] = self.request("/api/ps", timeout=10)
            result["status"] = "passed"
        except (OSError, ValueError, URLError, HTTPError, ModelError) as exc:
            result["blocker"] = f"{type(exc).__name__}: {exc}"
        return result
