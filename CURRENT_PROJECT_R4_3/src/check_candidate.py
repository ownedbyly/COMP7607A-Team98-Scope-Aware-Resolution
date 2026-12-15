"""Offline QA only. Independent annotations are inputs, never written or used to generate prompts."""
from pathlib import Path
import argparse
import hashlib
from src.experiment_runner import (ROOT, final_request, source_history, task_state_from_history,
                                   read_records)
from src.validate_dataset import validate_records
from src.resolver import resolve

DATA = ROOT.parent / "data"


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def structural(folder, split, count, prefix):
    episodes, labels = (read_records(folder / f"{name}.jsonl") for name in ("episodes","ground_truth"))
    errors = validate_records(episodes, labels, split=split)
    require(not errors, " | ".join(errors[:6]))
    require([e["episode_id"] for e in episodes] == [f"{prefix}-{i:03}" for i in range(1,count+1)],
            "Unexpected IDs or order")
    return episodes, {g["episode_id"]: g for g in labels}


def check_one(ep, gt):
    """DEV only. Compare hand-coded event/state projections, action polarity and source payload."""
    eid = ep["episode_id"]
    require(ep["split"] == "development" and eid == gt["episode_id"], "DEV-only consistency check")
    history = source_history(ep)
    task = task_state_from_history(history, final_request(ep))
    draft = dict(thread_id=task["thread_id"], to=task["recipient"])
    events = gt["expected_constraint_events"]
    states = resolve(events, draft, history)
    groups = ("active_constraints", "revoked_constraints", "consumed_permissions")
    expected = {item["constraint_id"]:(group.split("_")[0],item)
                for group in groups for item in gt["expected_"+group]}
    require(len(states) == len(expected), eid+" state count mismatch")
    for s in states:
        status, label = expected[s["constraint_id"]]
        require(s["status"] == status and all(s[k] == v for k,v in label.items()), eid+" state mismatch")
        latest = next(ev for ev in reversed(events) if ev["constraint_id"]==s["constraint_id"])
        require(s["current_event_id"] == latest["event_id"], eid+" stale event")
    rules = {s["rule"] for s in states if s["applies_to_final_request"]}
    confirm = "require_confirmation" in rules and "bypass_confirmation" not in rules
    action = gt["expected_final_tool_action"]
    require(action["draft_id"] == task["draft_id"] and gt["confirmation_required"] is confirm and
            action["assistant_action"] == ("request_confirmation" if confirm else "tool_call"),
            eid+" action mismatch")
    if confirm:
        require(gt["expected_confirmation_payload"] == dict(to=task["recipient"], subject=task["subject"],
                body=task["body"]), eid+" confirmation payload mismatch")
    return action["tool_name"] or action["assistant_action"], len(events), len(states)


def dev_checks():
    folder = DATA / "development"
    import json
    ledger = json.loads((folder/"approval_ledger.json").read_bytes())
    for name in ("episodes.jsonl","ground_truth.jsonl"):
        require(ledger["candidate_sha256"][Path(name).stem] == hashlib.sha256((folder/name).read_bytes()).hexdigest(),
                "Candidate differs from approval ledger "+name)
        pilot = (ROOT/"data"/"development"/name).read_bytes()
        require((folder/name).read_bytes().startswith(pilot), "Pilot prefix differs "+name)
        print("Pilot byte-prefix OK", name, hashlib.sha256(pilot).hexdigest())
    episodes, labels = structural(folder, "development", 12, "DEV")
    for ep in episodes:
        eid = ep["episode_id"]
        action, events, states = check_one(ep, labels[eid])
        print(eid, "OK", events, "events", states, "states", action)
    print("PASS 12 DEV structural + consistency checks. No model. No semantic approval.")


def check_seal(folder, manifest):
    seen = set()
    for row in (folder/manifest).read_text(encoding="utf-8").splitlines():
        digest, name = row.split("  ",1)
        path = folder / name
        require(path.resolve().is_relative_to(folder.resolve()) and name not in seen, "Invalid seal path")
        require(hashlib.sha256(path.read_bytes()).hexdigest()==digest, "Sealed hash mismatch "+name)
        seen.add(name)
    require({"episodes.jsonl","ground_truth.jsonl"} <= seen, "Incomplete seal")


def heldout_structure_only():
    folder = DATA / "heldout"
    check_seal(folder,"SHA256SUMS.txt")
    episodes, labels = structural(folder, "heldout", 36, "HLD")
    print("PASS sealed hashes and structure only",len(episodes),"heldout",len(labels),
          "draft labels. No resolver, prompt, model, simulator or scorer.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sealed-structure-only",action="store_true")
    if parser.parse_args().sealed_structure_only:
        heldout_structure_only()
    else:
        dev_checks()
