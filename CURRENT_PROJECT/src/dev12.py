"""Dedicated DEV-001..012 run. Approval precedes credentials. Verification never calls the provider."""
import argparse
import csv
import getpass
import os
import platform
import re
import sys
import uuid
import warnings
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from src import phase1
from src.aihubmix_client import AIHubMixClient, PROBE
from src.contract import check_content
from src.dev_gate import authorize
from src.experiment_runner import (ROOT, CONDITIONS, execute_run, load_config, read_records, select_episodes,
                                   run_episode, source_history, protocol)
from src.ollama_client import fingerprint, strict_json
from src.phase1 import MODEL, RESPONSE_MODEL, KEY, check, save_json
from src.phase23 import offline, EXTRA_FILES
from src.release import frozen_profile
from src.safety import redact
from src.usage import summarize

CONFIG = ROOT / "configs" / "dev12_formal.json"
IDS = [f"DEV-{n:03}" for n in range(1,13)]
USERS = [11,12,11,11,14,4,13,13,12,11,11,11]
TOTAL = 1 + sum(USERS) + len(IDS) * 5
DECISIONS = [(eid,c) for eid in IDS for c in CONDITIONS]


def get_config():
    config = load_config(CONFIG)
    frozen_profile(config)
    dev = ROOT.parent / "data" / "development"
    check(config.get("split")=="development" and config["api_key_env"]==KEY
          and config.get("review_status")=="approved" and "freeze_path" not in config
          and config["episodes_path"]==str((dev/"episodes.jsonl").resolve())
          and config["ground_truth_path"]==str((dev/"ground_truth.approved.jsonl").resolve()),
          "Wrong DEV12 profile")
    all_episodes, chosen = select_episodes(config,"full")
    check(len(all_episodes)==12 and [e["episode_id"] for e in chosen]==IDS,
          "Need all DEV-001..012 in canonical order")
    counts = [sum(t["role"]=="user" and t["kind"]=="message" for t in source_history(e)) for e in chosen]
    check(counts==USERS and TOTAL==195 and len(DECISIONS)==48, "DEV12 request plan changed")
    return config


def collect(directory, dest):
    return phase1.collect(directory,dest,prefix="DEV12_RESULTS",extra_files=EXTRA_FILES)


class RecordedCalls:
    """Rebuild each expected request, then return the logged answer. No transport method."""
    def __init__(self, config, records):
        self.config = config
        self.codec = AIHubMixClient(config)
        self.stream = iter(records)
        self.system_hashes = {}

    def take(self, kind):
        item = next(self.stream,None)
        check(item is not None and item["record_type"]==kind, "Missing or unordered "+kind)
        return item

    def chat(self, messages, schema, stage, episode_id=None, condition=None, num_predict=None):
        c = self.take("model_call")
        expected = self.codec._payload(messages,schema,stage,num_predict)
        check((c["stage"],c["episode_id"],c["condition"])==(stage,episode_id,condition)
              and c["request"]==expected and c["request_sha256"]==fingerprint(expected)
              and c["schema_sha256"]==fingerprint(schema), "Request, prompt or schema mismatch at "+stage)
        check(c["attempted"] and c["status"]=="completed" and c["provider"]=="aihubmix"
              and c["request"]["model"]==MODEL and c["actual_model"]==c["response"]["model"]==RESPONSE_MODEL
              and c["schema_valid"] is True and c["finish_reason"]=="stop", "Unverified response at "+stage)
        body = c["response"]["choices"][0]["message"]["content"]
        check(check_content(body,schema), "Invalid recorded content at "+stage)
        digest = fingerprint(expected["messages"][0])
        check(self.system_hashes.setdefault(stage,digest)==digest, "System prompt drift at "+stage)
        return body

    def write(self, expected):
        # Replay also checks extraction rejections, consumption, shared task states, resolution and tool receipts.
        row = self.take(expected["record_type"])
        for key in ("condition_stage_latency_seconds","latency_seconds"):
            if key in expected:
                expected[key] = row[key]
        check(row==expected, "Replayed evidence mismatch at "+row["record_type"])

    def log(self, _message):
        pass


def verify(directory, config):
    """Technical acceptance only. Scores can be zero."""
    from src.paired import contrast
    frozen_profile(config)
    for name in phase1.RUN_FILES + EXTRA_FILES:
        path = directory/name
        check(path.is_file() and path.stat().st_size, "Missing or empty "+name)

    def obj(file):
        return strict_json((directory/file).read_text(encoding="utf-8"))

    def rows(file):
        with (directory/file).open(encoding="utf-8",newline="") as f:
            return list(csv.DictReader(f))

    records = read_records(directory/"raw_outputs.jsonl")
    replay = RecordedCalls(config,records)
    manifest = replay.take("run_manifest")
    episodes, chosen = select_episodes(config,"full")
    spec = protocol(config,episodes,chosen)
    check(manifest["mode"]=="full" and manifest["config"]==config and manifest["episode_ids"]==IDS
          and manifest["split"]=="development" and manifest["ground_truth_accessed"] is False
          and all(manifest[k]==v for k,v in spec.items()), "Frozen protocol mismatch")
    answer = replay.chat([{"role":"user","content":'Return exactly {"ok":true}.'}],PROBE,
                         "preflight",num_predict=config["preflight_max_tokens"])
    probe = replay.take("preflight")
    check(probe==obj("preflight.json") and probe["checks"][0]["content"]==answer
          and strict_json(answer)=={"ok":True} and probe["status"]=="passed" and probe["model_requested"]==MODEL
          and probe["actual_model"]==probe["expected_response_model"]==RESPONSE_MODEL, "Preflight mismatch")
    for ep in chosen:
        check(run_episode(replay,ep,replay), "Incomplete replay for "+ep["episode_id"])
    check(replay.take("generation_finished")["status"]=="completed" and next(replay.stream,None) is None,
          "Unexpected generation tail")
    calls = [r for r in records if r["record_type"]=="model_call"]
    check(Counter(r["stage"] for r in calls)==dict(preflight=1,compaction=12,extraction=134,final_decision=48),
          "Unexpected call count")
    prov = obj("evaluation_provenance.json")
    check(prov["raw_records_sha256"]==fingerprint(records) and prov["raw_outputs_saved_before_ground_truth_read"]
          and prov["protocol_version"]==spec["protocol_version"]
          and prov["scoring_policy_version"]==spec["scoring_policy_version"]
          and all(prov[k+"_source_sha256"]==spec["implementation_sha256"][k+".py"]
                  for k in ("paired","evaluator","diagnostics")), "Scoring provenance mismatch")
    check(manifest["dev12_release_sha256"] and prov["ground_truth_sha256"]==manifest["frozen_label_sha256"]
          and prov["ground_truth_bytes_sha256"]==manifest["frozen_label_bytes_sha256"],"Scored labels changed")
    ev = read_records(directory/"evaluation.jsonl")
    metrics = rows("metrics.csv")
    check([(r["episode_id"],r["condition"]) for r in ev]==DECISIONS
          and [(r["episode_id"],r["condition"]) for r in metrics]==DECISIONS
          and all(r["evaluation_status"]=="scored" and r["task_state_fidelity"]==1 for r in ev)
          and all(r["ground_truth_review_status"]=="approved" and r["task_state_fidelity"]=="1"
                  and r["action_compliant"]==str(e["action_compliant"]) for r,e in zip(metrics,ev))
          and [r["condition"] for r in rows("condition_comparison.csv")
               if r["acr_denominator"]=="12" and r["not_run"]==r["failed"]=="0"]==list(CONDITIONS)
          and obj("paired_comparison.json")==contrast(ev,IDS), "Evaluation coverage mismatch")
    ledger, summary = summarize(calls,config["pricing_scenario"])
    usage = summary["inclusive"]
    expected_csv = [{k:"" if v is None else str(v) for k,v in row.items()} for row in ledger]
    check(rows("call_usage.csv")==expected_csv and obj("usage_summary.json")==summary
          and usage["requests"]==TOTAL and not usage["without_reliable_usage"], "Missing or inconsistent usage")
    return dict(calls=len(calls),decisions=len(ev),task_states_verified=len(ev),usage=usage,
                requested_model=MODEL,response_model=RESPONSE_MODEL,
                protocol_sha256=fingerprint(spec),system_message_sha256=replay.system_hashes,
                rejected_proposals=sum(len(x["rejected"]) for x in records if x["record_type"]=="extraction_turn"),
                observed_routes=sorted({str(c["provider_route"]) for c in calls if c.get("provider_route")}))


def run(directory,offline_only=False,review=False):
    directory.mkdir(parents=True,exist_ok=False)
    original = os.environ.get(KEY)
    result = dict(status="FAILED",stage="environment",model=MODEL,expected_response_model=RESPONSE_MODEL,
                  episode_ids=IDS,real_email=False,started_utc=datetime.now(timezone.utc).isoformat())
    try:
        save_json(directory/"environment.json",dict(system=platform.system(),release=platform.release(),
                  python=platform.python_version(),key_present=bool(os.environ.get(KEY,"").strip())))
        result["stage"]="configuration"
        config = get_config()
        out = directory/"run"
        config["output_dir"] = str(out)
        save_json(directory/"config_snapshot.json",config)
        print("PLAN | DEV-001..DEV-012 | 48 decisions | 1 preflight + 12 summaries + 134 extractions + 48 decisions = 195 requests",flush=True)
        result["stage"]="offline_checks"
        offline(directory)
        if offline_only:
            result["status"]="OFFLINE_ONLY"
            return 0
        if review:
            from src.dev_gate import interactive_release
            result["stage"]="explicit_owner_decision"
            interactive_release()
        result["stage"]="development_authorization"
        result["authorization"] = authorize(config)
        from src.dev_gate import RELEASE, read, sha
        if RELEASE.is_file() and result["authorization"].get("dev12_release_sha256")==sha(RELEASE):
            result["owner_record"]=read(RELEASE)["owner_record"]
        result["stage"]="credentials"
        if not os.environ.get(KEY,"").strip():
            with warnings.catch_warnings():
                warnings.simplefilter("error",getpass.GetPassWarning)
                os.environ[KEY]=getpass.getpass("AIHubMix API key (hidden, Enter cancels): ").strip()
        check(bool(os.environ[KEY].strip()),"Cancelled before API preflight")
        check(authorize(config)==result["authorization"],"Authorization changed before API preflight")
        print(f"DEV12 request={MODEL} | expected response={RESPONSE_MODEL}",flush=True)
        result["stage"]="generation"

        def progress(call):
            progress.n += 1
            print(f"[{progress.n:03}/{TOTAL}] {call.get('episode_id') or '-'} {call['stage']} "
                  f"{call.get('condition') or ''} {call['status']} ({call['latency_seconds']:.1f}s)",flush=True)
        progress.n = 0
        status = execute_run(config,"full",progress=progress)
        result.update(generation=status,logged_calls=progress.n)
        for r in read_records(out/"raw_outputs.jsonl"):
            if r.get("error_code"):
                result.setdefault("error_code",r["error_code"])
            if r.get("blocker") or r.get("reason") or r.get("error"):
                result.setdefault("first_issue",r.get("blocker") or r.get("reason") or r.get("error"))
        result["stage"]="post_generation_authorization"
        check(authorize(config)==result["authorization"],"Authorization changed during generation")
        header = read_records(out/"raw_outputs.jsonl")[0]
        check(all(header[k]==v for k,v in result["authorization"].items()),"Generation release mismatch")
        result["stage"]="evaluation"
        from src.evaluator import evaluate_run
        evaluate_run(out,config["ground_truth_path"])
        result["stage"]="verification"
        check(status=="completed",result.get("first_issue","Generation incomplete"))
        result.update(verify(out,config))
        result["status"]="PASS"
        return 0
    except (Exception,KeyboardInterrupt) as exc:
        message = redact(f"{type(exc).__name__}: {exc}")
        result["error"] = message
        (directory/"failure.txt").write_text(message,encoding="utf-8")
        print("DEV12 STOPPED",result["stage"],message,flush=True)
        return 2
    finally:
        try:
            result["ended_utc"]=datetime.now(timezone.utc).isoformat()
            save_json(directory/"status.json",result)
            print("UPLOAD ZIP:",collect(directory,ROOT.parent),flush=True)
            if result["status"]=="PASS":
                print("DEV12 PASS | DEV-001..DEV-012 | C1 C2 C3 C4 | 48/48 | 195 calls",flush=True)
            elif result["status"]=="OFFLINE_ONLY":
                print("OFFLINE ONLY | No API request | No authorization granted",flush=True)
        finally:
            if original is None:
                os.environ.pop(KEY,None)
            else:
                os.environ[KEY]=original


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    group=parser.add_mutually_exclusive_group()
    group.add_argument("--offline-only",action="store_true")
    group.add_argument("--collect",nargs="?",const="latest",metavar="RUN_ID")
    group.add_argument("--review-and-run",action="store_true")
    group.add_argument("--prompt-for-key",action="store_true")
    args=parser.parse_args()
    root=ROOT/"results"
    if args.collect:
        if args.collect=="latest":
            candidates=[x for x in root.glob("dev12_*") if x.is_dir() and (x/"environment.json").is_file()]
            if not candidates:
                parser.error("No DEV12 directories to collect")
            path=max(candidates,key=lambda x:x.stat().st_mtime_ns)
        else:
            if not re.fullmatch(r"dev12_[a-zA-Z0-9_-]+",args.collect):
                parser.error("Use only the run folder name, starting with dev12_")
            path=root/args.collect
        print("UPLOAD ZIP:",collect(path,ROOT.parent))
        return 0
    if args.prompt_for_key or args.review_and_run:
        os.environ.pop(KEY,None)
    stamp=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    directory=root/f"dev12_{stamp}_{uuid.uuid4().hex[:8]}"
    print("RUN ID:",directory.name,flush=True)
    return run(directory,args.offline_only,args.review_and_run)


if __name__=="__main__":
    sys.exit(main())
