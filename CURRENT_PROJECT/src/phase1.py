"""Windows smoke entry point and allowlisted collection. Standard library only."""
import argparse
import csv
import getpass
import hashlib
import json
import os
import platform
import subprocess
import sys
import uuid
import warnings
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from src.experiment_runner import (ROOT, CONDITIONS, execute_run, load_config, read_records,
                                   select_episodes, source_history)
from src.ollama_client import fingerprint, strict_json
from src.safety import redact, clean

CONFIG = ROOT/"configs"/"pilot_aihubmix_1017.json"
MODEL = "deepseek-v4.1-flash-1017"  # exact model ID sent in each API request
RESPONSE_MODEL = "deepseek-v4-1-flash-261017"  # pinned checkpoint echoed by AIHubMix
KEY = "AIHUBMIX_API_KEY"
EID = "DEV-001"
RUN_FILES = ("preflight.json","raw_outputs.jsonl","execution_log.txt","evaluation.jsonl",
             "evaluation_provenance.json","metrics.csv","condition_comparison.csv",
             "call_usage.csv","usage_summary.json","pilot_results.md")
TOP_FILES = ("environment.json","config_snapshot.json","tests.txt","dataset.txt","status.json","failure.txt")


def save_json(path, obj):
    path.write_text(json.dumps(clean(obj),ensure_ascii=False,indent=2,allow_nan=False), encoding="utf-8")


def collect(directory, dest, *, prefix="PHASE1_RESULTS", extra_files=()):
    """Copy text from known files only. Never enumerate environment, raw folders or arbitrary ZIPs."""
    directory = Path(directory)
    if directory.is_symlink() or (directory/"run").is_symlink():
        raise ValueError("Refusing a linked run")
    directory = directory.resolve(strict=True)
    if not (directory/"status.json").is_file() and not (directory/"environment.json").is_file():
        raise ValueError("No Phase 1 results at this path")
    dest.mkdir(parents=True, exist_ok=True)
    output = dest/f"{prefix}_{directory.name}_{uuid.uuid4().hex[:6]}.zip"
    digests = {}
    with zipfile.ZipFile(output,"x",zipfile.ZIP_DEFLATED) as z:
        for rel in list(TOP_FILES)+["run/"+name for name in RUN_FILES + extra_files]:
            p = directory/rel
            if not p.is_file() or p.is_symlink() or not p.resolve().is_relative_to(directory):
                continue
            text = p.read_bytes().decode("utf-8",errors="replace")
            if p.suffix in (".json",".jsonl"):
                try:
                    if p.suffix==".json":
                        obj = strict_json(text)
                        if clean(obj) != obj:
                            text = json.dumps(clean(obj),ensure_ascii=False,indent=2)
                    else:
                        lines = text.splitlines(keepends=True)
                        for pos,line in enumerate(lines):
                            obj = strict_json(line)
                            if clean(obj) != obj:
                                lines[pos] = json.dumps(clean(obj),ensure_ascii=False)+"\n"
                        text = "".join(lines)
                except ValueError:
                    text = redact(text)  # interrupted partial record
            else:
                text = redact(text)
            if os.environ.get(KEY, "").strip() and len(os.environ[KEY].strip())>=5 and os.environ[KEY].strip() in text:
                raise ValueError("Secret check failed")
            data = text.encode("utf-8")
            digests[rel] = hashlib.sha256(data).hexdigest()
            z.writestr(rel, data)
        z.writestr("SHA256SUMS.txt","".join(f"{sha}  {name}\n" for name,sha in sorted(digests.items())))
    with zipfile.ZipFile(output) as z:
        if z.testzip() is not None or not digests:
            raise ValueError("Invalid collection ZIP")
        for rel, sha in digests.items():
            if hashlib.sha256(z.read(rel)).hexdigest() != sha:
                raise ValueError("Collection checksum mismatch")
    return output


def check(condition, message):
    if not condition:
        raise ValueError(message)


def verify(directory, config, n_users):
    """Check observed evidence, independent of model scores or expected answers."""
    for name in RUN_FILES:
        path = directory/name
        check(path.is_file() and path.stat().st_size, f"Missing or empty {name}")
    records = read_records(directory/"raw_outputs.jsonl")
    def by(kind):
        return [r for r in records if r["record_type"] == kind]
    check(len(by("run_manifest"))==1 and records[0]["episode_ids"]==[EID]
          and records[0]["mode"]=="smoke" and records[0]["conditions"]==list(CONDITIONS)
          and records[0]["split"]=="development", "Unexpected run selection")
    check(records[-1]["record_type"]=="generation_finished" and records[-1]["status"]=="completed",
          "Generation incomplete")
    probe = strict_json((directory/"preflight.json").read_text(encoding="utf-8"))
    check(by("preflight")==[probe] and probe["status"]=="passed"
          and probe["model_requested"]==MODEL
          and probe["expected_response_model"]==RESPONSE_MODEL
          and probe["actual_model"]==RESPONSE_MODEL,
          "Preflight evidence missing or model identity mismatch")
    calls = by("model_call")
    check(Counter(c["stage"] for c in calls)==dict(preflight=1,final_decision=4,compaction=1,extraction=n_users),
          "Unexpected number of calls")
    check(all(c["status"]=="completed" and c["schema_valid"] is True and c["attempted"]
              and c["provider"]=="aihubmix" and c["actual_model"]==RESPONSE_MODEL
              and c["request"]["model"]==MODEL
              and c["request_sha256"]==fingerprint(c["request"]) for c in calls),
          "Failed call, model mismatch, invalid schema or request checksum")
    finals = [c for c in calls if c["stage"]=="final_decision"]
    check([c["condition"] for c in finals]==list(CONDITIONS), "Final calls do not cover C1-C4")
    cases = by("condition_result")
    check([r["condition"] for r in cases]==list(CONDITIONS) and all(
        r["episode_id"]==EID and r["status"]=="completed" and r["parsed_action"]["interface_valid"]
        and all(t["status"]=="completed" for t in r["tool_results"]) for r in cases), "Incomplete decisions")
    def fixed(c):
        req = c["request"]
        return ({k:v for k,v in req.items() if k!="messages"}, req["messages"][0],
                strict_json(req["messages"][-1]["content"])["final_request"],c["schema_sha256"])
    check(all(fixed(c)==fixed(finals[0]) for c in finals), "Final settings differ")
    check(all(c["request"]["max_tokens"]==config["options"]["max_tokens"]
              and c["request"]["temperature"]==config["options"]["temperature"]
              and c["request"]["response_format"]["type"]==config["response_mode"] for c in finals),
          "Configuration differs from transmitted parameters")
    ctx = [strict_json(c["request"]["messages"][-1]["content"])["context"] for c in finals]
    check([set(c) for c in ctx]==[{"history"},{"summary"},{"summary","constraint_events"},
                                   {"summary","resolved_constraint_states"}],"Unexpected contexts")
    summary, events, states = (by(k) for k in ("compacted_summary","extracted_events","resolved_states"))
    check(len(summary)==len(events)==len(states)==1
          and len([x for x in by("extraction_turn") if x["source"]=="user_message"])==n_users
          and all(c["summary"]==summary[0]["summary"] for c in ctx[1:])
          and events[0]["events"]==ctx[2]["constraint_events"]==cases[2]["extracted_events"]==cases[3]["extracted_events"]
          and states[0]["events_sha256"]==fingerprint(events[0]["events"])
          and states[0]["states"]==ctx[3]["resolved_constraint_states"], "Shared input integrity failed")
    prov = strict_json((directory/"evaluation_provenance.json").read_text(encoding="utf-8"))
    check(prov["raw_records_sha256"]==fingerprint(records) and prov["raw_outputs_saved_before_ground_truth_read"],
          "Evaluation provenance mismatch")
    evals = read_records(directory/"evaluation.jsonl")
    check([(r["episode_id"],r["condition"]) for r in evals]==[(EID,k) for k in CONDITIONS]
          and all(r["evaluation_status"]=="scored" for r in evals), "Incomplete scoring rows")
    for name,number in (("metrics.csv",4),("condition_comparison.csv",4),("call_usage.csv",len(calls))):
        with (directory/name).open(encoding="utf-8",newline="") as f:
            rows=list(csv.DictReader(f))
        check(len(rows)==number and (name=="call_usage.csv" or [r["condition"] for r in rows]==list(CONDITIONS)),
              f"Invalid rows in {name}")
    usage = strict_json((directory/"usage_summary.json").read_text(encoding="utf-8"))["inclusive"]
    check(usage["requests"]==len(calls),"Ledger did not include all requests")
    return dict(calls=len(calls), conditions=[r["condition"] for r in cases], usage=usage,
                requested_model=MODEL, response_model=RESPONSE_MODEL,
                rejected_proposals=sum(len(x["rejected"]) for x in by("extraction_turn")),
                observed_routes=sorted({str(c.get("provider_route")) for c in calls if c.get("provider_route")}))


def offline(directory):
    env = dict(os.environ)
    env.pop(KEY,None)
    env.update(PYTHONUTF8="1",PYTHONDONTWRITEBYTECODE="1")
    for name,args in [
        ("tests",["-m","unittest","discover","-s","tests","-v"]),
        ("dataset",["src/validate_dataset.py","--pilot","--episodes","data/development/episodes.jsonl",
                    "--ground-truth","data/development/ground_truth.jsonl"])]:
        proc = subprocess.run([sys.executable,"-X","utf8","-B",*args],cwd=ROOT,env=env,
                              stdout=subprocess.PIPE,stderr=subprocess.STDOUT,check=False)
        text = redact(proc.stdout.decode("utf-8","replace"))
        (directory/(name+".txt")).write_text(text,encoding="utf-8")
        check(proc.returncode==0 and (name!="tests" or ("Ran " in text and "Ran 0 tests" not in text)),
              f"Offline {name} failed. See {name}.txt")
        print("PASS", name, flush=True)


def get_config():
    config = load_config(CONFIG)
    check(config["provider"]=="aihubmix" and config["model"]==MODEL
          and config.get("expected_response_model")==RESPONSE_MODEL and config.get("require_model_echo")
          and config["api_key_env"]==KEY and config["split"]=="development"
          and config["episodes_path"]==str((ROOT/"data/development/episodes.jsonl").resolve())
          and config["ground_truth_path"]==str((ROOT/"data/development/ground_truth.jsonl").resolve()),
          "Unexpected Phase 1 profile")
    config["episode_ids"]=[EID]
    _, selected = select_episodes(config,"smoke")
    users = sum(t["role"]=="user" and t["kind"]=="message" for t in source_history(selected[0]))
    check(users==11 and config["options"]=={"temperature":0,"max_tokens":768}
          and config["extraction_num_predict"]==1800 and config["summary_num_predict"]==512
          and config["preflight_max_tokens"]==128 and config.get("disable_thinking") is True
          and config.get("response_mode")=="json_object", "Unexpected smoke request budget or profile")
    return config,users


def run(directory, offline_only=False, prompt=True):
    directory.mkdir(parents=True,exist_ok=False)
    result = {"status":"FAILED", "stage":"environment","model":MODEL,
              "expected_response_model":RESPONSE_MODEL,"episode_id":EID,
              "started_utc":datetime.now(timezone.utc).isoformat(),"real_email":False}
    save_json(directory/"environment.json",dict(system=platform.system(),release=platform.release(),
              python=platform.python_version(),key_present=bool(os.environ.get(KEY,"").strip())))
    original = os.environ.get(KEY)
    try:
        result["stage"]="configuration"
        config,users = get_config()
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
        print(f"SMOKE request={MODEL} | expected response={RESPONSE_MODEL} | DEV-001 | C1 C2 C3 C4 | at most {users+6} requests",flush=True)
        result["stage"]="generation"
        def progress(call):
            progress.n += 1
            print(f"  [{progress.n:02}/{users+6}] {call['stage']} {call.get('condition') or ''} "
                  f"{call['status']} ({call['latency_seconds']:.1f}s)",flush=True)
        progress.n = 0
        status = execute_run(config,"smoke",progress=progress)
        result["generation"]=status
        records = read_records(out/"raw_outputs.jsonl")
        for r in records:
            if r["record_type"]=="preflight":
                print("PREFLIGHT",r["status"].upper(),flush=True)
                if r.get("error_code"):
                    result["error_code"]=r["error_code"]
            if r["record_type"]=="condition_result":
                print(EID,r["condition"],r["status"],flush=True)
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
        result.update(verify(out,config,users))
        if result["usage"]["without_reliable_usage"]:
            print("WARNING: Missing or inconsistent usage. Cost estimate incomplete.")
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
                print("PHASE1 SMOKE PASS | DEV-001 | C1 C2 C3 C4 | 4/4 | 17 calls",flush=True)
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
            candidates=[x for x in root.glob("win_*") if x.is_dir() and (x/"environment.json").is_file()]
            if not candidates:
                parser.error("No smoke directories to collect")
            path=max(candidates,key=lambda x:x.stat().st_mtime_ns)
        else:
            import re
            if not re.fullmatch(r"win_[a-zA-Z0-9_-]+",args.collect):
                parser.error("Use only the run folder name, starting with win_")
            path=root/args.collect
        print("UPLOAD ZIP:",collect(path,ROOT.parent))
        return 0
    stamp=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    directory=root/f"win_{stamp}_{uuid.uuid4().hex[:8]}"
    print("RUN ID:",directory.name,flush=True)
    return run(directory,args.offline_only)


if __name__=="__main__":
    sys.exit(main())
