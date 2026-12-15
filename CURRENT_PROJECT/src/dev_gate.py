"""Separate review, owner release and generation. Never infer field approval from story approval."""
import json
import argparse
import hashlib
from pathlib import Path
from src.experiment_runner import ROOT, load_config, select_episodes, protocol, read_records
from src.release import frozen_profile, require, sha
from src.ollama_client import fingerprint, strict_json
from src.validate_dataset import validate_records

BASE=ROOT.parent
DATA=BASE/"data/development"
CONFIG=ROOT/"configs/dev12_formal.json"
GATE=BASE/"protocol"
PLAN=GATE/"DEV12_PROPOSAL.json"
RELEASE=GATE/"DEV12_RELEASE.json"
COPY=DATA/"ground_truth.approved.jsonl"
IDS=[f"DEV-{i:03d}" for i in range(1,13)]
BOUND=("protocol/PROTOCOL_V1.md","protocol/METRICS.md","protocol/DEV12_METHOD.md",
       "protocol/VALIDITY.md","data/development/approval_ledger.json",
       "data/development/coverage_matrix.csv","data/development/episodes.jsonl",
       "CURRENT_PROJECT/configs/dev12_formal.json","audit/DEV_GT_AUDIT.md",
       "RUN_DEV12.ps1","COLLECT_DEV12.ps1","DEV12_launcher.ps1")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(obj):
    return (json.dumps(obj,ensure_ascii=False,indent=2)+"\n").encode("utf-8")


def read(path):
    return strict_json(path.read_text(encoding="utf-8"))


def checked_config(cfg):
    expect=load_config(CONFIG)
    frozen_profile(cfg)
    require({k:v for k,v in cfg.items() if k!="output_dir"}==
            {k:v for k,v in expect.items() if k!="output_dir"} and
            Path(cfg["episodes_path"])==DATA/"episodes.jsonl" and
            Path(cfg["ground_truth_path"])==COPY and cfg["review_status"]=="approved"
            and cfg["split"]=="development","Use the unchanged formal DEV12 profile")


def prepare():
    """Standalone offline preparation only. Proposed labels are computed in memory, not saved."""
    cfg=load_config(CONFIG)
    checked_config(cfg)
    eps,chosen=select_episodes(cfg,"full")
    spec=protocol(cfg,eps,chosen)
    require(spec["episode_ids"]==IDS and len(eps)==12,"Need all 12 DEV cases in order")
    ledger=read(DATA/"approval_ledger.json")
    require([r["episode_id"] for r in ledger["records"] if r["owner_story_and_expected_behaviour"]=="approved"]==IDS,
            "Story approval mismatch")
    draft=DATA/"ground_truth.jsonl"
    require(sha(draft)==ledger["candidate_sha256"]["ground_truth"] and
            sha(cfg["episodes_path"])==ledger["candidate_sha256"]["episodes"],"Source changed")
    labels=read_records(draft)
    require(not validate_records(eps,labels,review_status="draft"),"Invalid source labels")
    prospective=[dict(r,review_status="approved") for r in labels]
    require(not validate_records(eps,prospective,review_status="approved"),"Invalid release projection")
    blob=b"".join((json.dumps(r,ensure_ascii=False,separators=(",",":"))+"\n").encode() for r in prospective)
    plan=dict(status="PROPOSED_ONLY",version="DEV12-R3",protocol=spec,
              files={n:sha(BASE/n) for n in BOUND},draft_sha256=sha(draft),
              projected_copy_sha256=digest(blob),projected_label_content_sha256=fingerprint(prospective),
              requests=195,decisions=48,heldout_authorized=False)
    return plan,blob


def issue(evidence):
    """Offline only, after explicit new field-level AND protocol approval. No network."""
    plan,blob=prepare()
    require(plan==read(PLAN),"Reviewed proposal changed")
    require(isinstance(evidence,dict) and evidence.get("proposal_sha256")==sha(PLAN)
            and all(evidence.get(k) is True for k in ("owner_gt_fields_approved","protocol_freeze_approved","budget_checked"))
            and all(isinstance(evidence.get(k),str) and evidence[k].strip() for k in ("date","source","statement")),
            "Missing owner decision on GT fields and protocol freeze")
    require(not RELEASE.exists() and not COPY.exists(),"Never replace an existing release")
    with COPY.open("xb") as out:
        out.write(blob)
    with RELEASE.open("xb") as out:
        out.write(encode(dict(status="DEV12_RELEASED",owner_record=evidence,plan=plan)))


def verify_frozen(config,spec):
    """Generation gate checks only approved fingerprints, never the annotation file."""
    require(RELEASE.is_file(),"DEV12 LOCKED: field approval and protocol freeze pending")
    checked_config(config)
    release=read(RELEASE)
    plan=read(PLAN)
    owner=release.get("owner_record",{})
    require(release.get("status")=="DEV12_RELEASED" and release.get("plan")==plan and
            plan["protocol"]==spec and spec["episode_ids"]==IDS and
            owner.get("proposal_sha256")==sha(PLAN) and all(owner.get(k) is True for k in
            ("owner_gt_fields_approved","protocol_freeze_approved","budget_checked")) and
            all(isinstance(owner.get(k),str) and owner[k].strip() for k in ("date","source","statement"))
            and plan["files"]=={n:sha(BASE/n) for n in BOUND},"Release, profile, code or data changed")
    return dict(dev12_release_sha256=sha(RELEASE),frozen_label_sha256=plan["projected_label_content_sha256"],
                frozen_label_bytes_sha256=plan["projected_copy_sha256"])


def authorize(config):
    """Independent offline label verification before opening a client."""
    require(RELEASE.is_file(),"DEV12 LOCKED: field approval and protocol freeze pending")
    plan,blob=prepare()
    evidence=verify_frozen(config,plan["protocol"])
    require(plan==read(PLAN) and COPY.is_file() and COPY.read_bytes()==blob,"Unapproved or changed GT copy")
    return evidence


if __name__=="__main__":
    args=argparse.ArgumentParser(description="Offline DEV12 release controls, no experiment.")
    args.add_argument("--owner-record",type=Path)
    inputs=args.parse_args()
    if inputs.owner_record:
        issue(read(inputs.owner_record))
        authorize(load_config(CONFIG))
        print("Offline DEV12 freeze verified. No API call.")
    else:
        require(prepare()[0]==read(PLAN),"Proposal changed")
        print("Proposal verified",sha(PLAN),"released" if RELEASE.exists() else "LOCKED")


def interactive_release():
    """No default decision. A user must explicitly authorize exactly this proposal on a terminal."""
    import sys
    from datetime import datetime, timezone, timedelta
    require(sys.stdin.isatty(),"Approval requires an interactive console")
    require(not RELEASE.exists() and not COPY.exists(),"Previous release exists. No automatic rerun.")
    plan,_=prepare()
    require(plan==read(PLAN),"Proposal changed. Stop before approval.")
    reviewed=sha(PLAN)
    print("DEV12-R3 | approval of field labels and protocol only | NO held-out")
    print("Proposal SHA-256:",reviewed)
    print("DEV fields reviewed against 12 histories: no unresolved action conflicts.")
    print("Wait: 001 002 003 005 006 007 | Send in simulator: 004 008 009 010 011 012")
    print("009: send alone cannot identify parent revocation. Check both states and actions.")
    print("One full run: 195 API calls, 48 decisions. No automatic retries.")
    print("1017 checkpoint | temperature 0 | strict ACR | same task state | labels remain archived.")
    print("Check the project budget (CNY 120 target / 150 ceiling). See audit/DEV_GT_AUDIT.md")
    print("and protocol/DEV12_METHOD.md in the package root before deciding.")
    print("I approve the audited DEV12 GT fields, freeze this protocol, confirm budget room")
    print("and authorize one paid development run only. Enter alone cancels.")
    decision=input("To agree, type APPROVE DEV12: ")
    require(decision=="APPROVE DEV12","Approval cancelled. No key or API request.")
    issue(dict(proposal_sha256=reviewed,owner_gt_fields_approved=True,protocol_freeze_approved=True,
               budget_checked=True,date=datetime.now(timezone(timedelta(hours=8))).isoformat(),
               source="Local owner console, DEV12-R3 review-and-run",
               statement=decision,scope="Audited fields, protocol freeze, budget and one DEV run only"))
    print("Frozen DEV12 release saved. The original draft and the held-out seal are unchanged.")
