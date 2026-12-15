#!/usr/bin/env python3
"""Safe continuation for the one interrupted Team 98 R4 clean Development run.

Default mode is offline planning only. Paid requests require --execute and a second
interactive approval. Existing source evidence is never modified.
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import platform
import shutil
import sys
import uuid
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT.parent
sys.path.insert(0, str(PROJECT_ROOT))

import r4
import r4_core
from src import experiment_runner as run
from src.aihubmix_client import AIHubMixClient, PROBE
from src.ollama_client import ModelError, fingerprint, strict_json
from src.phase1 import MODEL, RESPONSE_MODEL, KEY
from src.safety import redact

APPROVAL = "APPROVE R4 CONTINUATION 79"
NEW_CALL_CAP = 79
EXPECTED_OLD_CALLS = 117
EXPECTED_OLD_SUCCESS = 116  # includes the successful preflight
EXPECTED_OLD_EXPERIMENT_SUCCESS = 115
EXPECTED_FAILED = 1
EXPECTED_DECISIONS = 30
EXPECTED_FAILED_KEY = ("extraction", "DEV-008", None)


def now():
    return datetime.now(timezone.utc).isoformat()


def read_json(path):
    return strict_json(Path(path).read_text(encoding="utf-8"))


def write_json(path, obj):
    with Path(path).open("x", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")


def read_jsonl(path):
    rows = []
    for line_no, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            raise ValueError(f"Blank JSONL line at {line_no}")
        rows.append(strict_json(line))
    return rows


def locate_source_run(explicit):
    if explicit:
        p = Path(explicit).resolve()
        if not p.is_dir():
            raise ValueError(f"Source run directory does not exist: {p}")
        return p
    candidates = []
    for p in (PACKAGE_ROOT / "runs").glob("clean_*"):
        status_file = p / "status.json"
        if status_file.is_file():
            try:
                st = read_json(status_file)
            except Exception:
                continue
            if st.get("mode") == "clean" and st.get("status") == "INCOMPLETE":
                candidates.append(p)
    if len(candidates) != 1:
        raise ValueError(
            f"Expected exactly one incomplete clean R4 source run; found {len(candidates)}. "
            "Use --source-run to specify it explicitly."
        )
    return candidates[0]


class PartialReplay(r4_core.Replay):
    """Replay the incomplete source run exactly, including its one failed transport call."""
    def __init__(self, cfg, records):
        super().__init__(cfg, records, "clean")
        self.last_error_code = None
        self.failed_seen = 0
        self.completed_seen = 0

    def chat(self, messages, schema, stage, episode_id=None, condition=None, num_predict=None):
        c = self.take("model_call")
        self.n += 1
        payload = self.codec._payload(messages, schema, stage, num_predict)
        r4_core.require(
            (c["stage"], c["episode_id"], c["condition"]) == (stage, episode_id, condition)
            and c["request"] == payload
            and c["request_sha256"] == fingerprint(payload)
            and c["schema_sha256"] == fingerprint(schema),
            "Source replay request/prompt/schema mismatch",
        )
        if c.get("status") == "failed":
            r4_core.require(
                c.get("origin") == "live"
                and c.get("attempted") is True
                and c.get("error_code") == "TRANSPORT"
                and c.get("http_status") is None
                and stage == "extraction"
                and episode_id == "DEV-008",
                "Unexpected failed call; continuation is not authorized for this source",
            )
            self.failed_seen += 1
            self.last_error_code = c["error_code"]
            raise ModelError(c["error"])
        body = r4_core.check_call(c, payload, schema, (stage, episode_id, condition))
        r4_core.require(c.get("origin") == "live", "Source call is not a live provider response")
        self.completed_seen += 1
        return r4_core.normalize(body, stage, episode_id, self.write)


def verify_partial_source(source_run):
    """No API. Validate release, hashes, frozen labels, exact record replay and stop point."""
    r4.check_release()
    r4.verify_manifest(source_run, release=False)

    status = read_json(source_run / "status.json")
    require = r4_core.require
    require(status.get("mode") == "clean" and status.get("status") == "INCOMPLETE",
            "Source run is not the expected incomplete clean R4 run")
    require(status.get("lock") == r4.sha(r4.LOCK), "Source run R4 lock mismatch")
    require(status.get("new_calls") == EXPECTED_OLD_CALLS
            and status.get("decisions") == EXPECTED_DECISIONS,
            "Source run call/decision counts differ from the audited interruption")

    cfg = r4.config("clean", source_run)
    spec, episodes = r4_core.protocol(cfg)
    owner = read_json(source_run / "owner.json")
    freeze = read_json(source_run / "freeze.json")
    labels = read_jsonl(source_run / "labels.approved.jsonl")
    raw_path = source_run / "run" / "raw_outputs.jsonl"
    records = read_jsonl(raw_path)
    require(owner.get("mode") == "clean" and owner.get("statement") == r4.PHRASES["clean"]
            and owner.get("cap") == r4.PLANS["clean"]
            and owner.get("binding", {}).get("lock") == r4.sha(r4.LOCK)
            and owner.get("binding", {}).get("source") == r4.sha(cfg["episodes_path"]),
            "Owner approval binding mismatch")
    require(freeze.get("mode") == "clean" and freeze.get("policy") == r4_core.POLICY
            and freeze.get("release") == r4.sha(r4.LOCK)
            and freeze.get("owner") == r4.sha(source_run / "owner.json")
            and freeze.get("protocol") == spec
            and freeze.get("label_bytes") == r4.sha(source_run / "labels.approved.jsonl")
            and freeze.get("labels") == fingerprint(labels),
            "Freeze or approved label binding mismatch")

    calls = [x for x in records if x.get("record_type") == "model_call"]
    counts = Counter(x.get("stage") for x in calls)
    statuses = Counter(x.get("status") for x in calls)
    failed = [x for x in calls if x.get("status") == "failed"]
    require(len(calls) == EXPECTED_OLD_CALLS
            and statuses == Counter({"completed": EXPECTED_OLD_SUCCESS, "failed": EXPECTED_FAILED})
            and counts == Counter({"extraction": 78, "final_decision": 30,
                                   "compaction": 8, "preflight": 1}),
            "Source call ledger differs from expected R4 interruption")
    failed_call = failed[0]
    require(calls[-1] is failed_call
            and (failed_call.get("stage"), failed_call.get("episode_id"), failed_call.get("condition"))
                == EXPECTED_FAILED_KEY
            and failed_call.get("error_code") == "TRANSPORT"
            and failed_call.get("request", {}).get("model") == MODEL,
            "The only failed call is not the expected DEV-008 C3 extraction transport failure")

    head = records[0]
    require(head.get("record_type") == "run_manifest"
            and head.get("mode") == "full" and head.get("r4_mode") == "clean"
            and head.get("ground_truth_accessed") is False
            and r4.stable(head.get("config", {})) == r4.stable(cfg)
            and head.get("freeze_sha256") == fingerprint(freeze)
            and head.get("frozen_label_sha256") == freeze["labels"]
            and head.get("frozen_label_bytes_sha256") == freeze["label_bytes"]
            and head.get("summary_policy") == r4_core.POLICY,
            "Source run manifest mismatch")
    for k, v in spec.items():
        require(head.get(k) == v, "Source protocol mismatch: " + k)

    # Re-run the original generation path against recorded responses. The single failed
    # call is replayed as a failure, so no provider request is made.
    replay = PartialReplay(cfg, records)
    replay.take("run_manifest")
    probe_body = replay.chat(
        [{"role": "user", "content": 'Return exactly {"ok":true}.'}],
        PROBE, "preflight", num_predict=cfg["preflight_max_tokens"]
    )
    probe = replay.take("preflight")
    require(probe.get("status") == "passed"
            and probe.get("actual_model") == RESPONSE_MODEL
            and strict_json(probe_body) == {"ok": True}
            and probe.get("checks", [{}])[0].get("content") == probe_body,
            "Recorded preflight replay mismatch")

    stopped_at = None
    for index, episode in enumerate(episodes):
        completed = run.run_episode(replay, episode, replay)
        if not completed:
            stopped_at = episode["episode_id"]
            for tail in episodes[index + 1:]:
                for condition in run.CONDITIONS:
                    replay.write(run.unrun_record(
                        tail["episode_id"], condition,
                        f"Stopped after pipeline failure in {episode['episode_id']}"
                    ))
            break
    generation = replay.take("generation_finished")
    require(stopped_at == "DEV-008" and generation.get("status") == "incomplete"
            and replay.failed_seen == 1 and replay.completed_seen == EXPECTED_OLD_SUCCESS
            and next(replay.stream, None) is None,
            "Source run could not be reproduced exactly through its interruption")

    completed_decisions = sum(
        x.get("record_type") == "condition_result" and x.get("status") == "completed"
        for x in records
    )
    require(completed_decisions == EXPECTED_DECISIONS, "Completed decision count mismatch")
    return {
        "source_run": source_run,
        "config": cfg,
        "episodes": episodes,
        "records": records,
        "calls": calls,
        "failed_call": failed_call,
        "preflight": probe,
        "source_raw_sha256": r4.sha(raw_path),
        "source_raw_records_fingerprint": fingerprint(records),
        "source_manifest_sha256": r4.sha(source_run / "SHA256SUMS.txt"),
        "source_run_id": source_run.name,
        "replayed_calls": EXPECTED_OLD_SUCCESS,
        "new_call_cap": NEW_CALL_CAP,
        "remaining_stage_plan": {
            "compaction": 4,
            "extraction": 57,
            "final_decision": 18,
        },
    }


class ContinuationBoundary:
    """Reuse successful source responses; retry its one failed request once; then go live."""
    def __init__(self, cfg, store, source_calls, source_preflight, cap=NEW_CALL_CAP):
        self.config = cfg
        self.store = store
        self.client = AIHubMixClient(cfg, self.log)
        self.source_calls = source_calls
        self.source_index = 0
        self.source_preflight = source_preflight
        self.cap = cap
        self.new_calls = 0
        self.replayed_calls = 0
        self.failed_source_call = None
        self.failed_source_retried = False

    @property
    def last_error_code(self):
        return self.client.last_error_code

    def log(self, call):
        self.store.write(dict(call, origin="live"))
        print(f"NEW API {self.new_calls}/{self.cap} | {call.get('stage')} "
              f"{call.get('episode_id') or '-'} | {call.get('status')}", flush=True)

    def _live_chat(self, messages, schema, stage, episode_id=None, condition=None, num_predict=None):
        if self.new_calls >= self.cap:
            raise RuntimeError("Continuation API request cap reached")
        self.new_calls += 1
        return self.client.chat(messages, schema, stage, episode_id, condition, num_predict)

    def chat(self, messages, schema, stage, episode_id=None, condition=None, num_predict=None):
        payload = self.client._payload(messages, schema, stage, num_predict)
        if self.source_index < len(self.source_calls):
            source = self.source_calls[self.source_index]
            self.source_index += 1
            if source.get("status") == "completed":
                body = r4_core.check_call(source, payload, schema, (stage, episode_id, condition))
                r4_core.require(source.get("origin") == "live", "Source response lineage mismatch")
                self.store.write(source)
                self.replayed_calls += 1
                return r4_core.normalize(body, stage, episode_id, self.store.write)

            # The only permitted failed record is the already-audited DEV-008 C3
            # extraction request. Verify the exact request before issuing one new call.
            r4_core.require(
                source is not None
                and source.get("error_code") == "TRANSPORT"
                and source.get("origin") == "live"
                and source.get("attempted") is True
                and source.get("request") == payload
                and source.get("request_sha256") == fingerprint(payload)
                and source.get("schema_sha256") == fingerprint(schema)
                and (stage, episode_id, condition) == EXPECTED_FAILED_KEY,
                "Failed source request does not match the current continuation point",
            )
            r4_core.require(not self.failed_source_retried, "Failed source request already retried")
            self.failed_source_call = source
            self.failed_source_retried = True
            print("RETRYING the one previously failed DEV-008 C3 extraction request once.", flush=True)

        return self._live_chat(messages, schema, stage, episode_id, condition, num_predict)

    def probe(self):
        content = self.chat(
            [{"role": "user", "content": 'Return exactly {"ok":true}.'}],
            PROBE, "preflight", num_predict=self.config["preflight_max_tokens"]
        )
        r4_core.require(
            content == self.source_preflight.get("checks", [{}])[0].get("content"),
            "Replayed preflight content differs from the source run",
        )
        return self.source_preflight


def archive_source_run(source_run, destination):
    with zipfile.ZipFile(destination, "x", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(source_run.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(source_run).as_posix())
    with zipfile.ZipFile(destination) as archive:
        if archive.testzip() is not None:
            raise ValueError("Source run archive CRC failure")


def show_plan(info):
    calls = info["calls"]
    successful_experiment = sum(
        c.get("status") == "completed" and c.get("stage") != "preflight" for c in calls
    )
    print("=" * 72)
    print("R4 CONTINUATION PLAN - OFFLINE ONLY")
    print("=" * 72)
    print("Source run:", info["source_run_id"])
    print("Source raw SHA-256:", info["source_raw_sha256"])
    print("Original API records:", len(calls), "(116 completed including preflight; 1 failed)")
    print("Successful experiment calls already available:", successful_experiment)
    print("Completed decisions: 30/48")
    print("Will replay without API:", info["replayed_calls"], "successful calls (includes preflight)")
    print("Will issue at most:", info["new_call_cap"], "new API requests")
    print("  - 4 compaction")
    print("  - 57 extraction (includes one retry of the failed DEV-008 C3 request)")
    print("  - 18 final decisions")
    print("No new ground-truth approval is requested; original approved labels and protocol remain frozen.")
    print("Held-out will NOT be accessed or run.")
    print("Original incomplete run will be archived and left unchanged.")
    print("Ollama is not used.")
    print("Estimated remaining cost from observed per-stage token averages: about CNY 0.29.")
    print("This is an estimate only; actual provider billing may differ.")
    print("=" * 72)


def run_continuation(info):
    source_run = info["source_run"]
    out = r4.RUNS / (
        "continuation_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        + "_" + uuid.uuid4().hex[:8]
    )
    out.mkdir(parents=True, exist_ok=False)
    for name in ("owner.json", "freeze.json", "labels.approved.jsonl"):
        shutil.copy2(source_run / name, out / name)

    archive_source_run(source_run, out / "source_incomplete_run.zip")

    approval = {
        "statement": APPROVAL,
        "timestamp_utc": now(),
        "source_run_id": info["source_run_id"],
        "source_raw_sha256": info["source_raw_sha256"],
        "new_api_call_cap": NEW_CALL_CAP,
        "scope": "Continue the same frozen DEV12 protocol by replaying prior successful responses and issuing only missing requests.",
        "heldout_authorized": False,
    }
    write_json(out / "continuation_approval.json", approval)

    cfg = r4.config("clean", out)
    spec, episodes = r4_core.protocol(cfg)
    freeze = read_json(out / "freeze.json")
    owner = read_json(out / "owner.json")

    lineage = {
        "type": "R4 continuation lineage",
        "source_run_id": info["source_run_id"],
        "source_raw_sha256": info["source_raw_sha256"],
        "source_raw_records_fingerprint": info["source_raw_records_fingerprint"],
        "source_manifest_sha256": info["source_manifest_sha256"],
        "source_failed_call_request_sha256": info["failed_call"]["request_sha256"],
        "source_failed_call_error_code": info["failed_call"]["error_code"],
        "source_failed_call_stage": info["failed_call"]["stage"],
        "source_failed_call_episode_id": info["failed_call"]["episode_id"],
        "replayed_successful_calls_expected": info["replayed_calls"],
        "new_api_call_cap": NEW_CALL_CAP,
        "remaining_stage_plan": info["remaining_stage_plan"],
        "original_run_unchanged": True,
        "same_model": MODEL,
        "expected_response_model": RESPONSE_MODEL,
        "same_r4_lock_sha256": r4.sha(r4.LOCK),
        "same_protocol_fingerprint": fingerprint(spec),
        "heldout_accessed": False,
    }
    write_json(out / "recovery_lineage.json", lineage)

    run_dir = out / "run"
    run_dir.mkdir()
    store = run.RunStore(run_dir)
    status = "FAILED"
    generation = "not_started"
    decisions = None
    boundary = None
    start = now()
    try:
        store.write(dict(
            record_type="run_manifest",
            created_at=now(),
            mode="full",
            r4_mode="clean",
            config=cfg,
            **spec,
            ground_truth_accessed=False,
            freeze_sha256=fingerprint(freeze),
            frozen_label_sha256=freeze["labels"],
            frozen_label_bytes_sha256=freeze["label_bytes"],
            summary_policy=r4_core.POLICY,
        ))
        store.log("R4 continuation started; source incomplete run preserved separately.")
        boundary = ContinuationBoundary(
            cfg, store, info["calls"], info["preflight"], NEW_CALL_CAP
        )
        probe = boundary.probe()
        store.write(probe)
        r4_core.save(run_dir / "preflight.json", probe)

        generation = "completed"
        for index, episode in enumerate(episodes):
            store.log(f"Continuation: {episode['episode_id']}")
            if not run.run_episode(boundary, episode, store):
                generation = "incomplete"
                for tail in episodes[index + 1:]:
                    for condition in run.CONDITIONS:
                        store.write(run.unrun_record(
                            tail["episode_id"], condition,
                            f"Stopped after pipeline failure in {episode['episode_id']}"
                        ))
                break

        store.write(dict(record_type="generation_finished", status=generation, finished_at=now()))
        store.log("Continuation generation closed: " + generation)
    except (Exception, KeyboardInterrupt) as exc:
        generation = "incomplete"
        store.log("Continuation stopped: " + redact(f"{type(exc).__name__}: {exc}"))
        try:
            store.write(dict(record_type="generation_finished", status="incomplete", finished_at=now()))
        except Exception:
            pass
        print("CONTINUATION STOPPED:", redact(f"{type(exc).__name__}: {exc}"), flush=True)
    finally:
        store.close()

    raw = run.read_records(run_dir / "raw_outputs.jsonl")
    model_calls = [x for x in raw if x.get("record_type") == "model_call"]
    decisions_completed = sum(
        x.get("record_type") == "condition_result" and x.get("status") == "completed"
        for x in raw
    )
    if boundary is not None:
        lineage.update({
            "replayed_successful_calls_actual": boundary.replayed_calls,
            "new_api_calls_actual": boundary.new_calls,
            "failed_source_request_retried": boundary.failed_source_retried,
            "new_retry_status": next(
                (c.get("status") for c in model_calls
                 if c.get("request_sha256") == info["failed_call"]["request_sha256"]
                 and c.get("started_at") != info["failed_call"].get("started_at")),
                None,
            ),
        })
        # Add a compact, secret-free record of the old failed attempt and its replacement.
        with (out / "recovery_attempts.jsonl").open("x", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps({
                "attempt": "original_failed_request",
                "request_sha256": info["failed_call"]["request_sha256"],
                "error_code": info["failed_call"]["error_code"],
                "error": redact(info["failed_call"].get("error", "")),
                "started_at": info["failed_call"].get("started_at"),
                "source_run_id": info["source_run_id"],
            }, ensure_ascii=False) + "\n")
            retry = next((c for c in model_calls
                          if c.get("request_sha256") == info["failed_call"]["request_sha256"]
                          and c.get("started_at") != info["failed_call"].get("started_at")), None)
            if retry:
                f.write(json.dumps({
                    "attempt": "continuation_retry",
                    "request_sha256": retry["request_sha256"],
                    "status": retry["status"],
                    "error_code": retry.get("error_code"),
                    "actual_model": retry.get("actual_model"),
                    "started_at": retry.get("started_at"),
                }, ensure_ascii=False) + "\n")
        (out / "recovery_lineage.json").write_text(
            json.dumps(lineage, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    cfg = r4.config("clean", out)
    try:
        decisions = r4.analyze(out, cfg, "clean", None)
        if generation == "completed":
            r4_core.require(boundary is not None
                            and boundary.source_index == len(info["calls"])
                            and boundary.replayed_calls == EXPECTED_OLD_SUCCESS
                            and boundary.failed_source_retried
                            and boundary.new_calls == NEW_CALL_CAP,
                            "Continuation call lineage/count mismatch")
            raw_hash = fingerprint(run.read_records(run_dir / "raw_outputs.jsonl"))
            status = "VERIFYING"
            status_obj = {
                "mode": "clean", "status": status, "lock": r4.sha(r4.LOCK),
                "started": start, "ended": now(), "generation": generation,
                "stage": "verification", "decisions": decisions_completed,
                "new_calls": len(model_calls), "replayed_successful_calls": boundary.replayed_calls,
                "new_api_calls": boundary.new_calls, "raw": raw_hash,
                "source_run_id": info["source_run_id"],
            }
            write_json(out / "status.json", status_obj)
            r4.manifest(out)
            verified_hash = r4.verify_complete(out, cfg, "clean")
            r4_core.require(verified_hash == raw_hash, "Verified raw hash changed")
            status_obj["status"] = "VERIFIED"
            status_obj["verified_raw_sha256"] = verified_hash
            (out / "status.json").write_text(
                json.dumps(status_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            (out / "SHA256SUMS.txt").unlink()
            r4.manifest(out)
            r4.verify_manifest(out)
            status = "VERIFIED"
        else:
            status_obj = {
                "mode": "clean", "status": "INCOMPLETE", "lock": r4.sha(r4.LOCK),
                "started": start, "ended": now(), "generation": generation,
                "stage": "generation", "decisions": decisions_completed,
                "new_calls": len(model_calls),
                "replayed_successful_calls": boundary.replayed_calls if boundary else 0,
                "new_api_calls": boundary.new_calls if boundary else 0,
                "source_run_id": info["source_run_id"],
                "error": "Continuation stopped before all 48 decisions completed.",
            }
            write_json(out / "status.json", status_obj)
            r4.manifest(out)
            r4.verify_manifest(out)
            status = "INCOMPLETE"
    except Exception as exc:
        status_obj = {
            "mode": "clean", "status": "FAILED", "lock": r4.sha(r4.LOCK),
            "started": start, "ended": now(), "generation": generation,
            "stage": "analysis_or_verification", "decisions": decisions_completed,
            "new_calls": len(model_calls),
            "replayed_successful_calls": boundary.replayed_calls if boundary else 0,
            "new_api_calls": boundary.new_calls if boundary else 0,
            "source_run_id": info["source_run_id"],
            "error": redact(f"{type(exc).__name__}: {exc}"),
        }
        if (out / "status.json").exists():
            (out / "status.json").unlink()
        write_json(out / "status.json", status_obj)
        if (out / "SHA256SUMS.txt").exists():
            (out / "SHA256SUMS.txt").unlink()
        r4.manifest(out)
        r4.verify_manifest(out)
        status = "FAILED"

    r4.pack(out)
    archive = out.with_suffix(".zip")
    print("=" * 72)
    print("R4 CONTINUATION", status)
    print("Replayed successful calls:", boundary.replayed_calls if boundary else 0)
    print("New API requests:", boundary.new_calls if boundary else 0, "/", NEW_CALL_CAP)
    print("Completed decisions:", decisions_completed, "/ 48")
    print("Results:", archive)
    print("Original source run was not modified.")
    print("=" * 72)
    return archive, status


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-run", help="Path to the original runs/clean_* directory")
    parser.add_argument("--execute", action="store_true", help="Authorize and execute the continuation")
    args = parser.parse_args()

    source = locate_source_run(args.source_run)
    info = verify_partial_source(source)
    show_plan(info)
    if not args.execute:
        print("PLAN ONLY: no API key requested; no network request; no model inference.")
        return 0

    print("\nThis will reuse 116 successful calls and make at most 79 new API requests.")
    print("The original failed attempt remains preserved. One new attempt is made for that request.")
    print("No automatic retries. Held-out remains sealed.")
    answer = input(f"Type exactly {APPROVAL!r} to proceed (Enter cancels): ").strip()
    if answer != APPROVAL:
        print("Cancelled. No API request was made.")
        return 0

    os.environ.pop(KEY, None)
    key = getpass.getpass("AIHubMix API key (hidden): ").strip()
    if len(key) < 5:
        print("Cancelled: no API key supplied.")
        return 2
    os.environ[KEY] = key
    try:
        archive, final_status = run_continuation(info)
        return 0 if final_status == "VERIFIED" else 2
    finally:
        os.environ.pop(KEY, None)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (Exception, KeyboardInterrupt) as exc:
        print("STOP:", redact(f"{type(exc).__name__}: {exc}"))
        sys.exit(2)
