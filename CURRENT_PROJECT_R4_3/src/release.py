"""Offline release control. A candidate checksum is never permission to run held-out.

No execution or approval happens on import. The offline packager reads independently
approved annotations in a separate process. Only verify_authorization is used by generation.
"""
import argparse
import hashlib
import json
import re
from pathlib import Path

from src.ollama_client import strict_json, fingerprint
from src.phase1 import MODEL, RESPONSE_MODEL


def require(ok, message):
    if not ok:
        raise ValueError(message)


def frozen_profile(config):
    require(config.get("provider") == "aihubmix" and config.get("model") == MODEL
            and config.get("expected_response_model") == RESPONSE_MODEL
            and config.get("require_model_echo") is True and config.get("disable_thinking") is True
            and config.get("options") == {"temperature":0,"max_tokens":768}
            and config.get("response_mode") == "json_object" and config.get("preflight_max_tokens")==128
            and config.get("summary_num_predict")==512 and config.get("extraction_num_predict")==1800,
            "Version 1 requires the pinned model and exact decoding profile")


def verify_authorization(frozen, spec, config, mode, count):
    """No GT file access. Verify an explicit prior release and the actual generation inputs."""
    require(isinstance(frozen,dict) and frozen.get("status")=="released-after-development"
            and frozen.get("protocol")==spec and mode=="full" and count==36
            and spec["split"]=="heldout" and spec["episode_ids"]==[f"HLD-{i:03}" for i in range(1,37)]
            and config.get("review_status")=="approved"
            and all(re.fullmatch("[a-f0-9]{64}",str(frozen.get(k,""))) for k in (
                "ground_truth_sha256","ground_truth_bytes_sha256","development_run_sha256",
                "development_labels_sha256","approval_record_sha256","episodes_bytes_sha256")),
            "Held-out freeze mismatch or incomplete release")
    frozen_profile(config)
    require(frozen.get("protocol_sha256")==fingerprint(spec), "Release digest differs from protocol")
    require(frozen["episodes_bytes_sha256"]==sha(config["episodes_path"]), "Held-out source bytes changed")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def prepare(config, dev_directory, approval_file=None):
    """Separate offline QA, never called by a generation process. Does not assign any labels."""
    from src.experiment_runner import select_episodes, protocol, read_records, CONDITIONS
    from src.validate_dataset import validate_records
    frozen_profile(config)
    require(config.get("split")=="heldout" and config.get("review_status")=="approved"
            and config.get("freeze_path"), "Need approved held-out config and a new freeze path")
    episodes, selected = select_episodes(config,"full")
    spec = protocol(config, episodes, selected)
    gt = read_records(config["ground_truth_path"])
    errors = validate_records(episodes,gt,split="heldout",review_status="approved")
    require(not errors, "Approved labels required: "+" | ".join(errors[:3]))
    dev = Path(dev_directory)
    raw = read_records(dev/"raw_outputs.jsonl")
    proof = strict_json((dev/"evaluation_provenance.json").read_text(encoding="utf-8"))
    header = raw[0]
    require(raw[-1].get("record_type")=="generation_finished" and raw[-1].get("status")=="completed"
            and header.get("split")=="development" and header.get("mode")=="full"
            and header.get("episode_ids")==[f"DEV-{i:03}" for i in range(1,13)]
            and proof.get("raw_records_sha256")==fingerprint(raw)
            and proof.get("raw_outputs_saved_before_ground_truth_read") is True,
            "A verified, closed full DEV run is required")
    require(proof.get("protocol_version")==spec["protocol_version"]
            and proof.get("scoring_policy_version")==spec["scoring_policy_version"]
            and all(proof.get(name+"_source_sha256")==spec["implementation_sha256"][name+".py"]
                    for name in ("diagnostics","evaluator","paired")), "DEV scoring code differs")
    for k in ("protocol_version","scoring_policy_version","conditions","final_prompt_sha256","tools_sha256",
              "schemas_sha256","preprocessing_prompts_sha256","implementation_sha256"):
        require(header.get(k)==spec[k], "DEV protocol differs at "+k)
    frozen_profile(header["config"])
    decisions = [r for r in raw if r["record_type"]=="condition_result"]
    require([(r["episode_id"],r["condition"]) for r in decisions if r["status"]=="completed"] ==
            [(i,c) for i in header["episode_ids"] for c in CONDITIONS], "Incomplete development results")
    calls = [r for r in raw if r["record_type"]=="model_call"]
    require(len(calls)==195 and sum(r["stage"]=="final_decision" for r in calls)==48 and all(
        r["status"]=="completed" and r.get("actual_model")==RESPONSE_MODEL and
        r["request"]["model"]==MODEL and r.get("schema_valid") is True for r in calls),
        "Unverified DEV model or schema")
    expected = dict(protocol_sha256=fingerprint(spec), ground_truth_sha256=fingerprint(gt),
                    development_run_sha256=fingerprint(raw),
                    development_labels_sha256=proof["ground_truth_sha256"])
    if approval_file is None:
        return expected  # Display only. Omits the release status and all approval flags.
    attest = strict_json(Path(approval_file).read_text(encoding="utf-8"))
    require(all(attest.get(k)==v for k,v in expected.items()) and all(
            attest.get(k) is True for k in ("owner_authorized","labels_reviewed","development_closed",
                                             "budget_checked","protocol_frozen")), "Approval record mismatch")
    frozen = dict(status="released-after-development",protocol=spec,approval_record_sha256=sha(approval_file),
                  episodes_bytes_sha256=sha(config["episodes_path"]),
                  ground_truth_bytes_sha256=sha(config["ground_truth_path"]), **expected)
    verify_authorization(frozen,spec,config,"full",len(episodes))
    return frozen


if __name__ == "__main__":
    from src.experiment_runner import load_config
    parser = argparse.ArgumentParser(description="Offline only. Never starts a run.")
    parser.add_argument("--config",required=True)
    parser.add_argument("--dev-directory",required=True)
    parser.add_argument("--approval-file")
    parser.add_argument("--show-digests",action="store_true")
    parser.add_argument("--check-only",action="store_true")
    args=parser.parse_args()
    cfg=load_config(args.config)
    if args.show_digests:
        print(json.dumps(prepare(cfg,args.dev_directory),indent=2))
        raise SystemExit(0)
    if not args.approval_file:
        parser.error("Approval file required to check or create a release")
    release=prepare(cfg,args.dev_directory,args.approval_file)
    path=Path(cfg["freeze_path"])
    if args.check_only:
        require(strict_json(path.read_text(encoding="utf-8"))==release,"Frozen release mismatch")
        print("Verified offline release")
    else:
        with path.open("x",encoding="utf-8") as out:
            json.dump(release,out,indent=2)
        print("Wrote offline release",path)
