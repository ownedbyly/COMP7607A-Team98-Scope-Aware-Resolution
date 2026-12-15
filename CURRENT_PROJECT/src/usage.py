"""Count each physical request once. Keep missing usage and unverified prices explicit."""
import math
import json
import csv
from pathlib import Path

RATE_KEYS = {"input_usd_per_million", "output_usd_per_million", "cny_per_usd"}


def check_rates(rates):
    if not isinstance(rates, dict) or set(rates) != RATE_KEYS or not all(
        type(n) in (float, int) and math.isfinite(n) and n > 0 for n in rates.values()
    ):
        raise ValueError("Missing or invalid price assumptions")


def count(call, key):
    if not call:
        return None
    obj = call.get("response")
    obj = obj if isinstance(obj, dict) else {}
    native = {"prompt_tokens":"prompt_eval_count", "completion_tokens":"eval_count"}.get(key)
    for source, name in ((obj,native), (obj.get("usage"),key), (call.get("usage"),key), (call,key)):
        if name and isinstance(source, dict) and name in source:
            value = source[name]
            if type(value) is int and value >= 0:
                return value
    return None


def scenario_cny(inputs, outputs, rates):
    if inputs is None or outputs is None or not rates:
        return None
    return round((inputs*rates["input_usd_per_million"] + outputs*rates["output_usd_per_million"])
                 * rates["cny_per_usd"] / 1_000_000, 10)


def summarize(calls, rates=None):
    if rates is not None:
        check_rates(rates)
    rows = []
    for i,c in enumerate(calls,1):
        inputs = count(c, "prompt_tokens")
        outputs = count(c, "completion_tokens")
        reported = count(c, "total_tokens")
        total = inputs+outputs if None not in (inputs,outputs) else None
        mismatch = reported is not None and total is not None and total != reported
        rows.append(dict(call=i, episode_id=c.get("episode_id"), condition=c.get("condition"),
                         stage=c["stage"], attempted=c.get("attempted", True), status=c["status"],
                         error_code=c.get("error_code"), schema_valid=c.get("schema_valid"),
                         actual_model=c.get("actual_model"), route=c.get("provider_route"),
                         request_sha256=c.get("request_sha256"), latency_seconds=c.get("latency_seconds"),
                         prompt_tokens=inputs, completion_tokens=outputs, provider_total=reported,
                         summed_tokens=total, usage_mismatch=mismatch,
                         estimated_cny=None if mismatch else scenario_cny(inputs,outputs,rates)))
    def totals(group):
        attempted = [r for r in group if r["attempted"]]
        known = [r for r in attempted if r["summed_tokens"] is not None and not r["usage_mismatch"]]
        complete = bool(attempted) and len(known) == len(attempted)
        inputs = sum(r["prompt_tokens"] for r in known) if known else None
        outputs = sum(r["completion_tokens"] for r in known) if known else None
        return dict(requests=len(attempted), failed_requests=sum(r["status"]=="failed" for r in attempted),
                    with_consistent_usage=len(known), without_reliable_usage=len(attempted)-len(known),
                    known_input_tokens=inputs, known_output_tokens=outputs,
                    total_tokens=inputs+outputs if complete else None,
                    estimated_cny=scenario_cny(inputs,outputs,rates) if complete else None,
                    api_wall_seconds=sum(r["latency_seconds"] for r in attempted)
                    if attempted and all(r["latency_seconds"] is not None for r in attempted) else None)
    return rows, dict(assumptions=rates, actual_billed_cny=None,
                      note="Scenario estimate only. No cache or discount credit. Check provider billing.",
                      inclusive=totals(rows), experiment=totals([r for r in rows if r["stage"]!="preflight"]),
                      preflight=totals([r for r in rows if r["stage"]=="preflight"]))


def write_ledger(directory, calls, rates=None):
    rows, summary = summarize(calls, rates)
    directory = Path(directory)
    with (directory/"call_usage.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["call","stage","status"])
        w.writeheader()
        w.writerows(rows)
    (directory/"usage_summary.json").write_text(json.dumps(summary, indent=2, allow_nan=False), encoding="utf-8")
    return summary
