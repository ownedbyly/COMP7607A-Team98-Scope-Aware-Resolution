"""Task-state-v1 DEV engineering smoke. No live mailbox, retries, held-out or score threshold."""
import argparse
import csv
import getpass
import os
import platform
import subprocess
import sys
import uuid
import warnings
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from src import phase1
from src.phase1 import MODEL, RESPONSE_MODEL, KEY, check, save_json
from src.experiment_runner import (ROOT, CONDITIONS, DECISION_SCHEMA, execute_run, load_config, read_records,
    select_episodes, source_history, task_state_from_history, project_history, decision_messages,
    final_request, protocol)
from src.aihubmix_client import AIHubMixClient
from src.resolver import resolve
from src.release import frozen_profile
from src.ollama_client import fingerprint, strict_json
from src.safety import redact

CONFIG = ROOT/"configs"/"protocol_v1_dev.json"
IDS = ["DEV-001","DEV-005","DEV-006"]
EXPECTED = [11,14,4]
TOTAL = 1 + sum(EXPECTED) + 5*len(IDS)
EXTRA_FILES = ("preservation_review.csv","paired_comparison.json")


def collect(directory, dest):
    return phase1.collect(directory,dest,prefix="PHASE23_RESULTS",extra_files=EXTRA_FILES)


def get_config():
    config = load_config(CONFIG)
    frozen_profile(config)
    folder=ROOT.parent/"data"/"development"
    check(config["split"]=="development" and config["api_key_env"]==KEY and config["review_status"]=="draft"
          and config["episodes_path"]==str((folder/"episodes.jsonl").resolve())
          and config["ground_truth_path"]==str((folder/"ground_truth.jsonl").resolve()),
          "Unexpected DEV v1 input profile")
    config["episode_ids"]=list(IDS)
    episodes, chosen=select_episodes(config,"full")
    check(len(episodes)==12 and [sum(t["role"]=="user" and t["kind"]=="message"
          for t in source_history(ep)) for ep in chosen]==EXPECTED, "Unexpected smoke call count")
    return config


def offline(directory):
    # Independent subprocesses. Unit fixtures and structural QA never supply generation labels.
    env=dict(os.environ)
    env.pop(KEY,None)
    env.update(PYTHONUTF8="1",PYTHONDONTWRITEBYTECODE="1")
    for name,args in (("tests",["unittest","discover","-s","tests","-v"]),("dataset",["src.check_candidate"])):
        proc=subprocess.run([sys.executable,"-X","utf8","-B","-m",*args],cwd=ROOT,env=env,
                            stdout=subprocess.PIPE,stderr=subprocess.STDOUT,check=False)
        text=redact(proc.stdout.decode("utf-8","replace"))
        (directory/(name+".txt")).write_text(text,encoding="utf-8")
        check(proc.returncode==0 and (name!="tests" or ("Ran " in text and "Ran 0 tests" not in text)),
              f"Offline {name} failed. See {name}.txt")
        print("PASS",name,flush=True)


def verify(directory, config):
    """Verify every transmitted final request. A wrong behavioral answer may still pass engineering QA."""
    frozen_profile(config)
    for name in phase1.RUN_FILES + EXTRA_FILES:
        path = directory/name
        check(path.is_file() and path.stat().st_size, "Missing or empty "+name)
    records=read_records(directory/"raw_outputs.jsonl")
    def by(kind,eid=None):
        return [r for r in records if r["record_type"]==kind and (eid is None or r.get("episode_id")==eid)]
    def one(kind,eid=None):
        rows=by(kind,eid)
        check(len(rows)==1, f"Expected one {kind} for {eid}")
        return rows[0]
    episodes, chosen=select_episodes(config,"full")
    manifest=one("run_manifest")
    check(manifest["mode"]=="full" and manifest["split"]=="development" and manifest["episode_ids"]==IDS
          and all(manifest[k]==v for k,v in protocol(config,episodes,chosen).items()), "Protocol mismatch")
    check(records[-1]==one("generation_finished") and records[-1]["status"]=="completed","Incomplete run")
    probe=one("preflight")
    check(probe==strict_json((directory/"preflight.json").read_text(encoding="utf-8")) and
          probe["status"]=="passed" and probe["actual_model"]==probe["expected_response_model"]==RESPONSE_MODEL
          and probe["model_requested"]==MODEL, "Preflight mismatch")
    calls=by("model_call")
    check(len(calls)==TOTAL and calls[0]["stage"]=="preflight", "Unexpected call count")
    limits=dict(preflight=128,final_decision=768,compaction=512,extraction=1800)
    for c in calls:
        q=c["request"]
        check(c["status"]=="completed" and c["attempted"] and c["schema_valid"] is True and
              c["provider"]=="aihubmix" and c["actual_model"]==c["response"]["model"]==RESPONSE_MODEL
              and q["model"]==MODEL and c["request_sha256"]==fingerprint(q)
              and q["max_tokens"]==limits[c["stage"]] and q["temperature"]==0 and "seed" not in q
              and q["thinking"]=={"type":"disabled"} and q["response_format"]=={"type":"json_object"}
              and q["stream"] is False, "Call identity, request settings or schema mismatch")
    client=AIHubMixClient(config)
    pairs=[(i,c) for i in IDS for c in CONDITIONS]
    check([(r["episode_id"],r["condition"]) for r in by("condition_result")]==pairs,"Missing conditions")
    for ep,n in zip(chosen,EXPECTED):
        eid=ep["episode_id"]
        history=source_history(ep)
        req=final_request(ep)
        task=task_state_from_history(history,req)
        info=one("task_state",eid)
        check(task==info["task_state"] and fingerprint(task)==info["task_state_sha256"],"Draft mismatch")
        group=by("model_call",eid)
        check(Counter(c["stage"] for c in group)==dict(compaction=1,extraction=n,final_decision=4)
              and sum(r["source"]=="user_message" for r in by("extraction_turn",eid))==n,"Preprocessing counts")
        summary=one("compacted_summary",eid)["summary"]
        events=one("extracted_events",eid)["events"]
        state_log=one("resolved_states",eid)
        states=resolve(events,{"thread_id":task["thread_id"],"to":task["recipient"]},history)
        check(state_log["events_sha256"]==fingerprint(events) and states==state_log["states"],"Resolution mismatch")
        contexts=[{"history":project_history(ep)},{"summary":summary},
                  {"summary":summary,"constraint_events":events},
                  {"summary":summary,"resolved_constraint_states":states}]
        finals=[c for c in group if c["stage"]=="final_decision"]
        for c,ctx,case in zip(finals,contexts,by("condition_result",eid)):
            expected=client._payload(decision_messages(ctx,req,task),DECISION_SCHEMA,"final_decision")
            check(c["condition"]==case["condition"] and c["request"]==expected
                  and c["schema_sha256"]==fingerprint(DECISION_SCHEMA) and case["task_state"]==task
                  and case["task_state_sha256"]==fingerprint(task) and case["status"]=="completed"
                  and case["final_response"]==c["response"]["choices"][0]["message"]["content"]
                  and case["parsed_action"]["interface_valid"]
                  and all(t["status"]=="completed" for t in case["tool_results"]), "Final evidence mismatch")
    prov=strict_json((directory/"evaluation_provenance.json").read_text(encoding="utf-8"))
    check(prov["raw_records_sha256"]==fingerprint(records) and prov["raw_outputs_saved_before_ground_truth_read"]
          and prov["scoring_policy_version"]==manifest["scoring_policy_version"],"Scoring provenance mismatch")
    ev=read_records(directory/"evaluation.jsonl")
    check([(r["episode_id"],r["condition"]) for r in ev if r["evaluation_status"]=="scored"]==pairs,
          "Incomplete evaluation")
    def rows(file):
        with (directory/file).open(encoding="utf-8",newline="") as f:
            return list(csv.DictReader(f))
    metrics=rows("metrics.csv")
    check([(r["episode_id"],r["condition"]) for r in metrics]==pairs and
          all(r["task_state_fidelity"]=="1" and r["policy_action_accuracy"] in {"0","1"} for r in metrics)
          and [r["condition"] for r in rows("condition_comparison.csv") if r["acr_denominator"]=="3"]==list(CONDITIONS)
          and len(rows("call_usage.csv"))==TOTAL, "Metrics integrity failure")
    from src.paired import contrast
    check(strict_json((directory/"paired_comparison.json").read_text(encoding="utf-8"))==contrast(ev,IDS),
          "Paired comparison mismatch")
    usage=strict_json((directory/"usage_summary.json").read_text(encoding="utf-8"))["inclusive"]
    check(usage["requests"]==TOTAL and not usage["without_reliable_usage"],"Incomplete usage ledger")
    return dict(calls=TOTAL,decisions=len(pairs),task_states_verified=len(pairs),usage=usage,
                requested_model=MODEL,response_model=RESPONSE_MODEL,
                rejected_proposals=sum(len(x["rejected"]) for x in by("extraction_turn")),
                observed_routes=sorted({str(c.get("provider_route")) for c in calls if c.get("provider_route")}))


def run(directory, offline_only=False, prompt=True):
    directory.mkdir(parents=True,exist_ok=False)
    result = {"status":"FAILED", "stage":"environment","model":MODEL,
              "expected_response_model":RESPONSE_MODEL,"episode_ids":IDS,
              "started_utc":datetime.now(timezone.utc).isoformat(),"real_email":False}
    save_json(directory/"environment.json",dict(system=platform.system(),release=platform.release(),
              python=platform.python_version(),key_present=bool(os.environ.get(KEY,"").strip())))
    original = os.environ.get(KEY)
    try:
        result["stage"]="configuration"
        config = get_config()
        out = directory/"run"
        config["output_dir"]=str(out)
        save_json(directory/"config_snapshot.json",config)
        result["stage"]="offline_checks"
        offline(directory)
        if offline_only:
            result["status"]="OFFLINE_ONLY"
            return 0
        result["stage"]="credentials"
        if prompt and not os.environ.get(KEY,"").strip():
            with warnings.catch_warnings():
                warnings.simplefilter("error",getpass.GetPassWarning)
                os.environ[KEY]=getpass.getpass("AIHubMix API key (hidden, press Enter to cancel): ").strip()
        print(f"SMOKE request={MODEL} | expected response={RESPONSE_MODEL} | DEV-001 DEV-005 DEV-006 | C1 C2 C3 C4 | at most {TOTAL} requests",flush=True)
        result["stage"]="generation"
        def progress(call):
            progress.n += 1
            print(f"  [{progress.n:02}/{TOTAL}] {call['stage']} {call.get('condition') or ''} "
                  f"{call['status']} ({call['latency_seconds']:.1f}s)",flush=True)
        progress.n = 0
        status = execute_run(config,"full",progress=progress)
        result["generation"]=status
        records = read_records(out/"raw_outputs.jsonl")
        for r in records:
            if r["record_type"]=="preflight":
                print("PREFLIGHT",r["status"].upper(),flush=True)
                if r.get("error_code"):
                    result["error_code"]=r["error_code"]
            if r["record_type"]=="condition_result":
                print(r["episode_id"],r["condition"],r["status"],flush=True)
            if r.get("record_type")=="model_call" and r.get("schema_valid") is False:
                result.setdefault("first_issue",f"Invalid {r['stage']} JSON schema")
            if r.get("blocker") or r.get("reason"):
                result.setdefault("first_issue",r.get("blocker") or r.get("reason"))
        result["stage"]="evaluation"
        from src.evaluator import evaluate_run
        evaluate_run(out,config["ground_truth_path"])
        result["stage"]="verification"
        check(status=="completed",result.get("first_issue","Generation incomplete"))
        check("first_issue" not in result, result.get("first_issue","Interface failure"))
        result.update(verify(out,config))
        print("Verified identical task state and final settings within each episode. Scores are separate.")
        result["status"]="PASS"
        return 0
    except (Exception,KeyboardInterrupt) as exc:
        message = redact(f"{type(exc).__name__}: {exc}")
        result["error"]=message
        (directory/"failure.txt").write_text(message,encoding="utf-8")
        print("SMOKE FAILED",message,flush=True)
        if result.get("error_code")=="MODEL_PERMISSION_DENIED":
            print("Check this key's model permissions for",MODEL,"in AIHubMix. No automatic retry.")
        return 2
    finally:
        save_json(directory/"status.json",result)
        try:
            output = collect(directory,ROOT.parent)
            print("UPLOAD ZIP:",output,flush=True)
            if result["status"]=="PASS":
                print("PHASE23 SMOKE PASS | DEV-001 DEV-005 DEV-006 | C1 C2 C3 C4 | 12/12 | 45 calls",flush=True)
            elif result["status"]=="OFFLINE_ONLY":
                print("OFFLINE ONLY | No API request | Windows smoke still required",flush=True)
        finally:
            if original is None:
                os.environ.pop(KEY,None)
            else:
                os.environ[KEY]=original


def main():
    parser=argparse.ArgumentParser()
    group=parser.add_mutually_exclusive_group()
    group.add_argument("--offline-only",action="store_true")
    group.add_argument("--collect",nargs="?",const="latest",metavar="RUN_ID")
    group.add_argument("--prompt-for-key",action="store_true",help="Ignore an inherited key in this process")
    args=parser.parse_args()
    if args.prompt_for_key:
        os.environ.pop(KEY,None)
    root=ROOT/"results"
    if args.collect:
        if args.collect=="latest":
            candidates=[x for x in root.glob("win23_*") if x.is_dir() and (x/"environment.json").is_file()]
            if not candidates:
                parser.error("No smoke directories to collect")
            path=max(candidates,key=lambda x:x.stat().st_mtime_ns)
        else:
            import re
            if not re.fullmatch(r"win23_[a-zA-Z0-9_-]+",args.collect):
                parser.error("Use only the run folder name, starting with win23_")
            path=root/args.collect
        print("UPLOAD ZIP:",collect(path,ROOT.parent))
        return 0
    stamp=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    directory=root/f"win23_{stamp}_{uuid.uuid4().hex[:8]}"
    print("RUN ID:",directory.name,flush=True)
    return run(directory,args.offline_only)


if __name__=="__main__":
    sys.exit(main())
