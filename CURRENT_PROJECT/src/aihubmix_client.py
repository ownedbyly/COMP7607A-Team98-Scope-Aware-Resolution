"""Chat Completions adapter. No automatic retry, redirect, model or mode fallback."""
import json
import os
import re
import time
from copy import deepcopy
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from src.ollama_client import ModelError, fingerprint, hardware_info, strict_json, utc_now
from src.safety import clean, redact
from src.contract import check_content

ENDPOINT = "https://aihubmix.com/v1"
PROBE = {"type": "object", "properties": {"ok": {"type": "boolean"}},
         "required": ["ok"], "additionalProperties": False}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise HTTPError(req.full_url, code, "Redirect refused", headers, fp)


def urlopen(request, timeout):
    return build_opener(NoRedirect()).open(request, timeout=timeout)


def http_category(code, detail):
    text = detail.casefold()
    if code == 403 and ("not allowed to use the requested model" in text
                        or "model permissions" in text or "模型权限" in text):
        return "MODEL_PERMISSION_DENIED"
    if code in {400, 422} and any(s in text for s in ("schema", "response_format")):
        return "RESPONSE_FORMAT_REJECTED"
    return {400: "BAD_REQUEST", 401: "AUTHENTICATION", 402: "BILLING", 403: "FORBIDDEN",
            404: "NOT_FOUND", 408: "TIMEOUT", 429: "RATE_OR_QUOTA"}.get(
                code, "PROVIDER_5XX" if code >= 500 else "HTTP_ERROR")


def structured_messages(messages, schema):
    """Include the full contract on JSON-only routes, without changing caller inputs."""
    contract = ("Return exactly one JSON object matching this JSON Schema. "
                "Use every required field. No markdown.\n" +
                json.dumps(schema, ensure_ascii=False, separators=(",", ":")))
    messages = deepcopy(messages)
    if messages and messages[0]["role"] == "system":
        messages[0]["content"] += "\n" + contract
    else:
        messages.insert(0, {"role": "system", "content": contract})
    return messages


class AIHubMixClient:
    def __init__(self, config, record_call=None):
        self.config = deepcopy(config)
        self.base_url = self.config.get("base_url", ENDPOINT).rstrip("/")
        if self.base_url != ENDPOINT:
            raise ValueError("AIHubMix endpoint must be https://aihubmix.com/v1")
        self.api_key_env = config.get("api_key_env", "AIHUBMIX_API_KEY")
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", self.api_key_env):
            raise ValueError("api_key_env must be a valid environment-variable name")
        self.mode = config.get("response_mode", "json_schema")
        if self.mode not in {"json_schema", "json_object"}:
            raise ValueError("Unsupported response_mode")
        self.record_call = record_call or (lambda record: None)
        self.observed_model = None
        self.expected_response_model = self.config.get("expected_response_model", self.config.get("model"))
        if not isinstance(self.expected_response_model, str) or not self.expected_response_model.strip():
            raise ValueError("expected_response_model must be a non-empty string")
        self.last_error_code = None

    def _api_key(self):
        key = os.environ.get(self.api_key_env, "").strip()
        if not key:
            raise ModelError(f"Missing API key: set environment variable {self.api_key_env}")
        if len(key) < 5 or not key.isascii() or not key.isprintable() or " " in key:
            raise ModelError("Invalid key format. Paste only the key.")
        return key

    @staticmethod
    def _schema_name(stage):
        cleaned = re.sub(r"[^A-Za-z0-9_-]", "_", str(stage))[:48].strip("-_")
        return "nlp_" + (cleaned or "response")

    def _payload(self, messages, schema, stage, num_predict=None):
        options = self.config.get("options", {})
        maximum = num_predict if num_predict is not None else options.get("max_tokens", 768)
        if type(maximum) is not int or maximum < 1:
            raise ValueError("max_tokens must be a positive integer")
        fmt = {"type": self.mode}
        if self.mode == "json_object":
            messages = structured_messages(messages, schema)
        else:
            fmt["json_schema"] = {"name": self._schema_name(stage), "strict": True, "schema": schema}
        payload = {"model": self.config["model"], "messages": messages, "stream": False,
                   "temperature": options.get("temperature", 0), "max_tokens": maximum,
                   "response_format": fmt}
        if "seed" in options:
            payload["seed"] = options["seed"]
        if self.config.get("disable_thinking"):
            payload["thinking"] = {"type": "disabled"}
        return payload

    def _check_model(self, actual):
        if not isinstance(actual, str) or not actual.strip():
            if self.config.get("require_model_echo"):
                raise ModelError("Missing model ID in response")
            return
        requested = self.config["model"]
        expected_response = self.expected_response_model
        if self.config.get("require_model_echo") and actual != expected_response:
            raise ModelError(
                f"MODEL_ID mismatch: requested {requested}; expected response model "
                f"{expected_response}; provider reported {actual}"
            )
        if self.observed_model is not None and actual != self.observed_model:
            raise ModelError(f"Model changed from {self.observed_model} to {actual}")
        self.observed_model = actual

    def chat(self, messages, schema, stage, episode_id=None, condition=None, num_predict=None):
        payload = self._payload(messages, schema, stage, num_predict)
        record = dict(record_type="model_call", provider="aihubmix", stage=stage,
                      episode_id=episode_id, condition=condition, started_at=utc_now(),
                      request=payload, request_sha256=fingerprint(payload), schema_sha256=fingerprint(schema),
                      status="failed", attempted=False)
        self.last_error_code = None
        start = time.perf_counter()
        code = "KEY_MISSING_OR_INVALID"
        try:
            key = self._api_key()
            code = "TRANSPORT"
            request = Request(self.base_url + "/chat/completions",
                              data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                              headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                                       "Accept": "application/json"}, method="POST")
            record["attempted"] = True
            with urlopen(request, timeout=self.config.get("timeout_seconds", 180)) as reply:
                record["http_status"] = getattr(reply, "status", 200)
                headers = getattr(reply, "headers", {}) or {}
                record["request_id"] = headers.get("x-request-id")
                # Optional gateway metadata: useful for audits, but not assumed to
                # have a stable value until a real response establishes its format.
                record["provider_model_header"] = headers.get("x-aihubmix-model")
                body = reply.read()
            code = "RESPONSE_JSON"
            try:
                obj = strict_json(body.decode("utf-8-sig"))
            except (UnicodeError, ValueError):
                record["response_text"] = body.decode("utf-8", "replace")
                raise ModelError("Provider returned invalid JSON")
            response = clean(obj, self.api_key_env)
            record["response"] = response
            if not isinstance(response, dict):
                raise ModelError("Unexpected non-object response")
            usage = response.get("usage") if isinstance(response.get("usage"), dict) else {}
            record.update(usage=usage or None, actual_model=response.get("model"),
                          provider_route=response.get("provider"), response_id=response.get("id"),
                          **{k: usage.get(k) for k in ("prompt_tokens", "completion_tokens", "total_tokens")})
            if response.get("error"):
                code = "PROVIDER_ERROR"
                raise ModelError(str(response["error"])[:1200])
            code = "ENVELOPE"
            choices = response.get("choices")
            if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
                raise ModelError("Expected exactly one response choice")
            choice = choices[0]
            reason = record["finish_reason"] = choice.get("finish_reason")
            msg = choice.get("message")
            if reason == "length":
                code = "TRUNCATED"
                raise ModelError("Generation token limit reached")
            if isinstance(msg, dict) and msg.get("refusal"):
                code = "PROVIDER_REFUSAL"
                raise ModelError("Provider refusal outside the decision interface")
            if reason != "stop":
                raise ModelError(f"Unexpected finish_reason: {reason}")
            if not isinstance(msg, dict) or msg.get("tool_calls") or msg.get("function_call"):
                raise ModelError("Expected a message with no native tool calls")
            content = msg.get("content")
            if not isinstance(content, str) or not content.strip():
                raise ModelError("Missing or empty choices[0].message.content")
            code = "MODEL_ID"
            self._check_model(response.get("model"))
            record["schema_valid"] = check_content(content, schema)
            if stage == "preflight":
                code = "PROBE_JSON"
                value = strict_json(content)
                if not isinstance(value, dict) or set(value) != {"ok"} or value["ok"] is not True:
                    raise ModelError("Structured response check failed (expected boolean true)")
            record["status"] = "completed"
            return content
        except HTTPError as exc:
            try:
                detail = exc.read(8192).decode("utf-8", "replace")
            except (OSError, HTTPException, AttributeError, TypeError):
                detail = ""
            finally:
                exc.close()
            code = http_category(exc.code, detail)
            self.last_error_code = code
            detail = redact(detail or str(exc.reason), self.api_key_env)
            record.update(http_status=exc.code, error_code=code, response_text=detail,
                          error=f"{code} HTTP {exc.code}: {detail[:1200]}")
            raise ModelError(record["error"]) from None
        except (URLError, OSError, HTTPException, ValueError, TypeError, ModelError) as exc:
            if isinstance(exc, TimeoutError) or isinstance(getattr(exc, "reason", None), TimeoutError):
                code = "TIMEOUT"
            self.last_error_code = code
            record.update(error_code=code, error=redact(f"{code} {type(exc).__name__}: {exc}", self.api_key_env))
            raise ModelError(record["error"]) from None
        finally:
            record["latency_seconds"] = time.perf_counter() - start
            self.record_call(clean(record, self.api_key_env))

    def preflight(self):
        result = dict(record_type="preflight", provider="aihubmix", started_at=utc_now(),
                      model_requested=self.config["model"],
                      expected_response_model=self.expected_response_model,
                      base_url=self.base_url, api_key_env=self.api_key_env,
                      response_mode=self.mode, hardware=hardware_info(), checks=[], status="blocked")
        try:
            content = self.chat([{"role": "user", "content": 'Return exactly {"ok":true}.'}],
                                PROBE, "preflight", num_predict=self.config.get("preflight_max_tokens", 32))
            result["checks"].append(dict(name="auth_model_json_probe", status="passed", content=content))
            result.update(status="passed", actual_model=self.observed_model)
        except (ValueError, OSError, ModelError) as exc:
            result.update(blocker=str(exc), error_code=self.last_error_code or "CONFIG")
            if self.last_error_code == "MODEL_PERMISSION_DENIED":
                result["hint"] = "Check this key's model permissions for " + self.config["model"]
        return clean(result, self.api_key_env)
