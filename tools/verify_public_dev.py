"""Offline replay of the public R4.2 edition. Check both recorded and revised code identities."""
import argparse
import json
import hashlib
from pathlib import Path
from collections import Counter


def sha_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def read_jsonl(path: Path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--package-root", required=True, type=Path)
    args = p.parse_args()
    root = args.package_root.resolve()
    import sys
    sys.path.insert(0, str(root))
    import resume

    # Revalidate the package's source lineage, original R4.1 release, archived
    # transport failures, and all recorded R4.2 request/reply journal entries.
    code_hash = resume.verify_code()
    source = resume.source()
    resume.r4.check_release()
    session = resume.Session(source, resume.Ledger(resume.J)).generate()
    if not session.full or session.count != 48 or session.missing:
        raise ValueError("R4.2 replay did not reconstruct all 48 Development decisions")
    session.evaluate()

    results = root / "results"
    packaged_raw = read_jsonl(results / "raw_outputs.jsonl")
    rebuilt_raw = session.rows
    if len(packaged_raw) != len(rebuilt_raw):
        raise ValueError("R4.2 raw record count differs from reconstructed evidence")
    # The reconstruction creates a fresh run-manifest timestamp. No other raw
    # record is allowed to differ.
    packaged_manifest_time = packaged_raw[0].get("created_at")
    packaged_finished_time = packaged_raw[-1].get("finished_at")
    rebuilt_raw[0]["created_at"] = packaged_manifest_time
    rebuilt_raw[-1]["finished_at"] = packaged_finished_time
    if packaged_raw != rebuilt_raw:
        raise ValueError("R4.2 raw evidence differs from the deterministic reconstruction")

    for name, rebuilt in session.evidence.items():
        target = results / name
        if name == "raw_outputs.jsonl":
            continue
        if name == "evaluation_provenance.json":
            actual = read_json(target)
            expected = json.loads(rebuilt.decode("utf-8"))
            if actual.get("raw_records_sha256") != resume.fp(packaged_raw):
                raise ValueError("Packaged provenance does not bind the packaged raw evidence")
            for key in set(actual) | set(expected):
                if key in {"evaluated_at", "raw_records_sha256"}:
                    continue
                if actual.get(key) != expected.get(key):
                    raise ValueError("R4.2 evaluation provenance drift: " + key)
        elif name.endswith(".jsonl"):
            actual_rows = read_jsonl(target)
            expected_rows = [json.loads(line) for line in rebuilt.decode("utf-8").splitlines() if line]
            if actual_rows != expected_rows:
                raise ValueError("R4.2 recomputed output mismatch: " + name)
        elif name.endswith(".json"):
            if read_json(target) != json.loads(rebuilt.decode("utf-8")):
                raise ValueError("R4.2 recomputed output mismatch: " + name)
        elif target.read_bytes() != rebuilt:
            raise ValueError("R4.2 recomputed output mismatch: " + name)

    status = read_json(results / "status.json")
    if not (status.get("verified_complete") is True and status.get("decisions") == 48
            and status.get("missing") == [] and status.get("heldout_accessed") is False
            and status.get("code") == "2658654cb3d820c29e7efa4f9b7c6ce1c10e903b9fe790295718df380fa7efe6"
            and code_hash == "e8e2673a579f8579ecc278001279986c7e34caa247e5115a6310d6a68449da6e"):
        raise ValueError("R4.2 status does not certify a complete Development-only run")

    calls = [r for r in packaged_raw if r.get("record_type") == "model_call"]
    stages = Counter(r.get("stage") for r in calls)
    if len(calls) != 195 or stages != Counter({"preflight": 1, "compaction": 12,
                                               "extraction": 134, "final_decision": 48}):
        raise ValueError("R4.2 model-call coverage mismatch")
    if any(r.get("status") != "completed" or r.get("http_status") != 200
           or r.get("actual_model") != resume.c.RESPONSE_MODEL
           or r.get("request", {}).get("model") != resume.c.MODEL
           for r in calls):
        raise ValueError("R4.2 contains an unaccepted or wrong-model call")
    action_compliant = sum(r["action_compliant"] for r in session.scores)

    summary_limits = Counter(r["request"]["max_tokens"] for r in calls if r["stage"] == "compaction")
    if summary_limits != Counter({512: 11, 768: 1}):
        raise ValueError("R4.2 summary budget profile mismatch")

    result = {
        "status": "VERIFIED_R4_2_DEVELOPMENT",
        "archive_root": root.name,
        "archive_sha256": None,
        "raw_outputs_sha256": sha_bytes((results / "raw_outputs.jsonl").read_bytes()),
        "results_manifest_sha256": sha_bytes((root / "PACKAGE.sha256").read_bytes()),
        "recovery_code_sha256": code_hash,
        "model_calls": len(calls),
        "stage_counts": dict(stages),
        "summary_token_limits": dict(summary_limits),
        "decisions": 48,
        "action_compliant": action_compliant,
        "c3_c4_complete_pairs": session.pairs["complete"],
        "c4_minus_c3_pp": session.pairs["delta_c4_minus_c3_pp"],
        "heldout_accessed": False,
        "reconstructed_outputs": ["raw_outputs.jsonl", "evaluation.jsonl", "metrics.csv",
                                   "paired_comparison.json", "evaluation_provenance.json"]
    }
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
