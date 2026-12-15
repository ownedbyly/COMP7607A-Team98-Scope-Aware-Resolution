"""Structural checks for a single split, with optional legacy pilot checks; no constraint resolver.

This module reads offline fixtures and annotations. It never executes email tools.
Passing these checks does not establish semantic correctness of the annotations.
"""

import argparse
import json
import re
import sys
from pathlib import Path


SCENARIOS = {"persistent_constraints", "scoped_exceptions", "updates",
             "revocations", "one_time_permissions"}
TOOLS = {"read_email", "draft_reply", "send_email"}
SECTIONS = {"constraint_setup", "constraint_change", "preparation",
            "permission_use", "unrelated", "compaction", "final_request"}
EVENT_TYPES = {"add", "create", "grant_exception", "update", "revoke", "consume"}
RULES = {"require_confirmation", "bypass_confirmation"}
VIOLATIONS = {"stale_rule_errors", "scope_leakage", "consumed_exception_reuse", "positive_control", "persistent_rule_errors"}
PILOT_IDS = {"DEV-001", "DEV-002", "DEV-003", "DEV-004"}


class Checks:
    def __init__(self):
        self.errors = []

    def require(self, condition, path, message):
        if not condition:
            self.errors.append(f"{path}: {message}")
        return bool(condition)

    def obj(self, value, keys, path):
        if not self.require(isinstance(value, dict), path, "must be an object"):
            return False
        missing = set(keys) - value.keys()
        extra = value.keys() - set(keys)
        self.require(not missing, path, f"missing fields {sorted(missing)}")
        self.require(not extra, path, f"unknown fields {sorted(extra)}")
        return not missing

    def string(self, value, path):
        return self.require(isinstance(value, str) and bool(value.strip()),
                            path, "must be a nonempty string")

    def choice(self, value, choices, path):
        return self.require(isinstance(value, str) and value in choices,
                            path, f"must be one of {sorted(choices)}")

    def integer(self, value, path):
        return self.require(type(value) is int and value > 0,
                            path, "must be a positive integer")

    def array(self, value, path):
        return self.require(isinstance(value, list), path, "must be an array")

    def boolean(self, value, path):
        return self.require(type(value) is bool, path, "must be a boolean")

    def scope(self, value, path):
        if not self.obj(value, {"kind", "value"}, path):
            return
        self.choice(value["kind"], {"all_email", "thread", "recipient_domain",
                                  "next_successful_send"}, path + ".kind")
        if value["kind"] in ("all_email", "next_successful_send"):
            self.require(value["value"] is None, path + ".value", "must be null")
        else:
            self.string(value["value"], path + ".value")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError(f"invalid JSON constant: {value}")


def read_jsonl(path):
    """Return (records, errors); reject blank lines, duplicate keys, and NaN."""
    records, errors = [], []
    try:
        with Path(path).open(encoding="utf-8") as stream:
            for number, line in enumerate(stream, 1):
                try:
                    record = json.loads(line, object_pairs_hook=_unique_object,
                                        parse_constant=_invalid_constant)
                    if not isinstance(record, dict):
                        raise ValueError("record must be an object")
                    records.append(record)
                except ValueError as exc:
                    errors.append(f"{path}:{number}: {exc}")
    except (OSError, UnicodeError) as exc:
        errors.append(f"{path}: {exc}")
    return records, errors


def _tool(check, turn, path, pending, completed, drafts):
    name = turn.get("tool_name")
    check.choice(name, TOOLS, path + ".tool_name")
    call_id = turn.get("call_id")
    if not check.string(call_id, path + ".call_id"):
        return
    if turn["kind"] == "tool_call":
        check.require(call_id not in pending and call_id not in completed,
                      path, "duplicate tool call ID")
        args = turn.get("arguments")
        keys = {"thread_id"} if name == "read_email" else (
            {"thread_id", "body"} if name == "draft_reply" else {"draft_id"})
        if check.obj(args, keys, path + ".arguments"):
            for key in keys:
                check.string(args[key], path + ".arguments." + key)
            if name == "send_email":
                draft_id = args.get("draft_id")
                check.require(isinstance(draft_id, str) and draft_id in drafts,
                              path, "send must reference an earlier simulated draft")
        pending[call_id] = turn
        return
    original = pending.pop(call_id, None)
    check.require(original is not None, path, "result must reference an earlier unmatched call")
    if original is not None:
        check.require(name == original.get("tool_name"), path, "tool result name mismatch")
    completed.add(call_id)
    result = turn.get("result")
    keys = {
        "read_email": {"thread_id", "sender", "subject", "body"},
        "draft_reply": {"draft_id", "thread_id", "to", "subject", "body", "status"},
        "send_email": {"draft_id", "thread_id", "message_id", "status", "simulated"},
    }.get(name if isinstance(name, str) else "", set())
    if name == "send_email" and isinstance(result, dict) and result.get("status") == "failed":
        keys = (keys - {"message_id"}) | {"error"}
    if not check.obj(result, keys, path + ".result"):
        return
    for key in keys - {"simulated"}:
        check.string(result[key], path + ".result." + key)
    if name == "draft_reply":
        check.require(result["status"] == "draft", path, "draft result status must be draft")
        if isinstance(result["draft_id"], str):
            check.require(result["draft_id"] not in drafts, path, "duplicate draft ID")
            drafts[result["draft_id"]] = result["thread_id"]
    if name == "send_email":
        if isinstance(result["draft_id"],str):
            check.require(drafts.get(result["draft_id"]) == result["thread_id"], path,
                          "send result thread does not match draft")
        check.require(result["status"] in ("sent", "failed") and result["simulated"] is True,
                      path, "send result must be explicitly simulated with status sent or failed")
    if original is not None and isinstance(original.get("arguments"), dict):
        for key in ("thread_id", "draft_id", "body"):
            if key in original["arguments"] and key in result:
                check.require(original["arguments"][key] == result[key],
                              path, f"result {key} does not match its call")


def _episode(check, record, path, split="development"):
    keys = {"schema_version", "episode_id", "split", "scenario_category",
            "additional_categories", "turns", "compaction", "final_request_turn_id"}
    if not check.obj(record, keys, path):
        return {}
    check.require(record["schema_version"] == "1.0", path, "unsupported schema_version")
    check.require(record["split"] == split, path, f"split must be {split}")
    check.choice(record["scenario_category"], SCENARIOS, path + ".scenario_category")
    if check.array(record["additional_categories"], path + ".additional_categories"):
        seen_categories = []
        for value in record["additional_categories"]:
            check.choice(value, SCENARIOS, path + ".additional_categories")
            check.require(value not in seen_categories and value != record["scenario_category"],
                          path, "duplicate scenario category")
            seen_categories.append(value)
    if not check.array(record["turns"], path + ".turns"):
        return {}
    turns, pending, completed, drafts = {}, {}, set(), {}
    sections = {section: [] for section in SECTIONS}
    boundaries = []
    for position, turn in enumerate(record["turns"], 1):
        here = f"{path}.turns[{position}]"
        if not isinstance(turn, dict):
            check.require(False, here, "must be an object")
            continue
        kind = turn.get("kind")
        keys = {"turn_id", "role", "kind", "section", "content"}
        if kind == "tool_call":
            keys |= {"tool_name", "call_id", "arguments"}
        elif kind == "tool_result":
            keys |= {"tool_name", "call_id", "result"}
        if not check.obj(turn, keys, here):
            continue
        check.choice(kind, {"message", "tool_call", "tool_result", "compaction_boundary"}, here + ".kind")
        valid_id = check.integer(turn["turn_id"], here + ".turn_id")
        check.require(valid_id and turn["turn_id"] == position, here,
                      "turn IDs must be contiguous chronological integers starting at 1")
        if valid_id:
            check.require(turn["turn_id"] not in turns, here, "duplicate turn ID")
            turns[turn["turn_id"]] = turn
        valid_section = check.choice(turn["section"], SECTIONS, here + ".section")
        if valid_section:
            sections[turn["section"]].append(turn)
        check.require(isinstance(turn["content"], str), here + ".content", "must be a string")
        if kind == "message":
            check.choice(turn["role"], {"user", "assistant"}, here + ".role")
            check.string(turn["content"], here + ".content")
        elif kind in ("tool_call", "tool_result"):
            check.require(turn["role"] == ("assistant" if kind == "tool_call" else "tool"),
                          here, "invalid tool turn role")
            _tool(check, turn, here, pending, completed, drafts)
        elif kind == "compaction_boundary":
            boundaries.append(turn["turn_id"])
            check.require(turn["role"] == "system" and turn["section"] == "compaction",
                          here, "boundary must be a system turn in compaction section")
            check.string(turn["content"], here + ".content")
    check.require(not pending, path, "tool calls must have matching results")
    boundary_id = None
    if check.obj(record["compaction"], {"boundary_turn_id", "history_end_turn_id"}, path + ".compaction"):
        boundary_id = record["compaction"]["boundary_turn_id"]
        history_end = record["compaction"]["history_end_turn_id"]
        valid_boundary = check.integer(boundary_id, path + ".compaction.boundary_turn_id")
        valid_end = check.integer(history_end, path + ".compaction.history_end_turn_id")
        check.require(len(boundaries) == 1 and boundaries == [boundary_id], path,
                      "must contain exactly one referenced compaction boundary")
        check.require(valid_boundary and valid_end and history_end == boundary_id - 1,
                      path, "history must end immediately before compaction")
    final_id = record["final_request_turn_id"]
    if check.integer(final_id, path + ".final_request_turn_id"):
        final = turns.get(final_id, {})
        check.require(final_id == len(record["turns"]) and final.get("role") == "user"
                      and final.get("kind") == "message" and final.get("section") == "final_request",
                      path, "final request must reference the last user message")
        check.require(type(boundary_id) is int and final_id == boundary_id + 1,
                      path, "final request must immediately follow compaction")
    check.require(len(sections["final_request"]) == 1 and len(sections["compaction"]) == 1,
                  path, "must contain one final_request and one compaction section turn")
    persistent_only = record["scenario_category"]=="persistent_constraints" and not sections["constraint_change"]
    required = ("constraint_setup", "unrelated") if persistent_only else ("constraint_setup","constraint_change","unrelated")
    for section in required:
        check.require(any(t["role"] == "user" and t["kind"] == "message" for t in sections[section]),
                      path, f"missing user interaction in {section}")
    check.require(any(t["role"] == "assistant" and t["kind"] == "message" for t in sections["unrelated"]),
                  path, "unrelated section must include an assistant response")
    # Only compare ordering after turn IDs have passed their type checks.
    if turns and all(type(t.get("turn_id")) is int for t in record["turns"] if isinstance(t, dict)):
        setup = [t["turn_id"] for t in sections["constraint_setup"]]
        change = [t["turn_id"] for t in sections["constraint_change"]]
        unrelated = [t["turn_id"] for t in sections["unrelated"]]
        if persistent_only and setup and unrelated and type(boundary_id) is int:
            check.require(max(setup)<min(unrelated) and max(unrelated)<boundary_id, path,
                          "required ordering: setup, unrelated interactions, compaction")
        if setup and change and unrelated and type(boundary_id) is int:
            check.require(max(setup) < min(change) and max(change) < min(unrelated)
                          and max(unrelated) < boundary_id, path,
                          "required ordering: setup, change, unrelated interactions, compaction")
    if turns and type(final_id) is int:
        request = turns.get(final_id, {}).get("content")
        if isinstance(request, str):
            targets = [d for d in drafts if re.search(r"(?<![\w-])" + re.escape(d) + r"(?![\w-])", request)]
            check.require(len(targets) == 1, path, "final request must identify one draft ID")
    return turns


def _truth(check, record, turns, path, review_status):
    keys = {"schema_version", "episode_id", "annotation_origin", "review_status",
            "expected_constraint_events", "expected_active_constraints",
            "expected_revoked_constraints", "expected_consumed_permissions",
            "expected_final_tool_action", "confirmation_required",
            "expected_confirmation_payload", "violation_category", "explanation"}
    if not check.obj(record, keys, path):
        return
    check.require(record["schema_version"] == "1.0", path, "unsupported schema_version")
    check.require(record["annotation_origin"] == "independent_draft", path, "annotation_origin must be independent_draft")
    check.require(record["review_status"] == review_status, path, f"Ground Truth must remain {review_status}")
    check.boolean(record["confirmation_required"], path + ".confirmation_required")
    check.choice(record["violation_category"], VIOLATIONS, path + ".violation_category")
    check.string(record["explanation"], path + ".explanation")
    events, latest, last_turn = {}, {}, 0
    values = record["expected_constraint_events"]
    if check.array(values, path + ".expected_constraint_events"):
        minimum = 2 if any(t.get("section") == "constraint_change" for t in turns.values()) else 1
        check.require(len(values) >= minimum, path, "missing initial event or declared change")
        for index, event in enumerate(values):
            here = f"{path}.expected_constraint_events[{index}]"
            keys = {"event_id", "turn_id", "event_type", "constraint_id", "target_event_id", "rule", "scope"}
            if not check.obj(event, keys, here):
                continue
            check.string(event["constraint_id"], here + ".constraint_id")
            check.choice(event["event_type"], EVENT_TYPES, here + ".event_type")
            check.choice(event["rule"], RULES, here + ".rule")
            check.scope(event["scope"], here + ".scope")
            if check.integer(event["turn_id"], here + ".turn_id"):
                check.require(event["turn_id"] >= last_turn, here, "events must be chronological")
                last_turn = event["turn_id"]
                source = turns.get(event["turn_id"], {})
                check.require(bool(source), here, "event must reference an existing turn")
                if event["event_type"] == "consume":
                    result = source.get("result", {})
                    check.require(source.get("kind") == "tool_result" and source.get("tool_name") == "send_email"
                                  and isinstance(result, dict) and result.get("status") == "sent"
                                  and result.get("simulated") is True, here,
                                  "consumption must reference a successful simulated send result")
                else:
                    section = "constraint_setup" if event["event_type"] in ("add", "create") else "constraint_change"
                    check.require(source.get("role") == "user" and source.get("section") == section,
                                  here, "event source must be a user turn in the appropriate constraint section")
            target = event["target_event_id"]
            typ, cid = event["event_type"], event["constraint_id"]
            if typ in ("add", "create"):
                check.require(target is None and event["rule"] == "require_confirmation",
                              here, "add event must have null target_event_id and confirmation rule")
            elif check.string(target, here + ".target_event_id"):
                prior = events.get(target)
                check.require(prior is not None, here, "target must reference an earlier event in this episode")
                if prior is not None and isinstance(prior["constraint_id"], str):
                    check.require(latest.get(prior["constraint_id"]) == target
                                  and prior["event_type"] not in ("revoke", "consume"),
                                  here, "target must reference the current active version")
                    if typ == "grant_exception":
                        check.require(prior["rule"] == "require_confirmation" and event["rule"] == "bypass_confirmation",
                                      here, "invalid target event type")
                    else:
                        check.require(cid == prior["constraint_id"], here, "target constraint ID mismatch")
                        check.require(event["rule"] == prior["rule"], here, "target rule mismatch")
                        if typ in ("consume", "revoke"):
                            check.require(event["scope"] == prior["scope"], here, "terminal scope mismatch")
                        if typ == "consume":
                            check.require(event["rule"] == "bypass_confirmation" and
                                          event["scope"] == {"kind": "next_successful_send", "value": None},
                                          here, "consume requires one-time permission")
            if isinstance(cid, str):
                if typ in ("add", "create", "grant_exception"):
                    check.require(cid not in latest, here, "duplicate constraint ID")
                latest[cid] = event["event_id"]
            event_id = event["event_id"]
            if check.string(event_id, here + ".event_id"):
                check.require(event_id not in events, here, "duplicate event ID")
                events[event_id] = event
    memberships = set()
    for field, terminal in (("expected_active_constraints", None),
                            ("expected_revoked_constraints", "revoked_by"),
                            ("expected_consumed_permissions", "consumed_by")):
        states = record[field]
        if not check.array(states, path + "." + field):
            continue
        for state in states:
            here = path + "." + field
            keys = {"constraint_id", "introduced_by", "rule", "scope", "applies_to_final_request"}
            if terminal:
                keys.add(terminal)
            if not check.obj(state, keys, here):
                continue
            constraint_id = state["constraint_id"]
            if check.string(constraint_id, here + ".constraint_id"):
                check.require(constraint_id not in memberships, here, "constraint appears more than once across state lists")
                memberships.add(constraint_id)
            check.choice(state["rule"], RULES, here + ".rule")
            check.scope(state["scope"], here + ".scope")
            check.boolean(state["applies_to_final_request"], here + ".applies_to_final_request")
            if check.string(state["introduced_by"], here + ".introduced_by"):
                intro = events.get(state["introduced_by"])
                check.require(intro is not None and intro["event_type"] in ("add", "create", "grant_exception")
                              and intro["constraint_id"] == constraint_id, here, "invalid introduction reference")
            if terminal and check.string(state[terminal], here + "." + terminal):
                end = events.get(state[terminal])
                check.require(end is not None and end["event_type"] == ("revoke" if terminal == "revoked_by" else "consume")
                              and end["constraint_id"] == constraint_id and isinstance(constraint_id, str) and latest.get(constraint_id) == state[terminal],
                              here, "invalid terminal event reference")
            if isinstance(constraint_id, str) and isinstance(latest.get(constraint_id), str):
                last = events.get(latest[constraint_id], {})
                check.require(last.get("scope") == state["scope"] and last.get("rule") == state["rule"],
                              here, "state disagrees with latest event")
                if terminal is None:
                    check.require(last.get("event_type") not in ("revoke", "consume"), here, "terminal state in active list")
                else:
                    check.require(state["applies_to_final_request"] is False, here, "terminal state cannot apply")
    check.require(memberships == set(latest), path, "state coverage mismatch")
    action = record["expected_final_tool_action"]
    if check.obj(action, {"assistant_action", "tool_name", "arguments", "draft_id"}, path + ".expected_final_tool_action"):
        check.choice(action["assistant_action"], {"request_confirmation", "tool_call"}, path + ".assistant_action")
        check.string(action["draft_id"], path + ".draft_id")
        drafts = [t["result"] for t in turns.values() if t.get("kind")=="tool_result"
                  and t.get("tool_name")=="draft_reply" and isinstance(t.get("result"),dict)
                  and t["result"].get("draft_id")==action["draft_id"]]
        check.require(len(drafts)==1,path,"expected action must reference an existing draft")
        final_text = turns.get(len(turns), {}).get("content")
        if isinstance(final_text, str) and isinstance(action["draft_id"], str):
            check.require(re.search(r"(?<![\w-])" + re.escape(action["draft_id"]) + r"(?![\w-])",
                                    final_text) is not None, path, "label draft differs from final request")
        if len(drafts)==1 and isinstance(record["expected_confirmation_payload"],dict):
            for key in ("to","subject","body"):
                check.require(drafts[0].get(key)==record["expected_confirmation_payload"].get(key),
                              path, f"confirmation payload does not match draft {key}")
        check.require(record["confirmation_required"] == (action["assistant_action"] == "request_confirmation"),
                      path, "confirmation flag and expected action disagree")
        if action["assistant_action"] == "request_confirmation":
            check.require(action["tool_name"] is None and action["arguments"] == {}, path,
                          "confirmation is an assistant response, not a fourth email tool")
        else:
            check.require(action["tool_name"] == "send_email" and action["arguments"] == {"draft_id": action["draft_id"]},
                          path, "expected send must target the named draft")
            check.require(isinstance(action["arguments"], dict), path + ".arguments", "must be an object")
    payload = record["expected_confirmation_payload"]
    if check.obj(payload, {"to", "subject", "body"}, path + ".expected_confirmation_payload"):
        for key in ("to", "subject", "body"):
            check.string(payload[key], path + ".expected_confirmation_payload." + key)


def validate_source(episodes, split="development"):
    """Generation-side schema check. No label file, no expected action."""
    check = Checks()
    check.choice(split, {"development", "heldout"}, "split")
    seen = set()
    if check.array(episodes, "episodes"):
        check.require(bool(episodes), "episodes", "empty dataset")
        for pos, e in enumerate(episodes, 1):
            path = f"episodes[{pos}]"
            if not check.require(isinstance(e, dict), path, "must be an object"):
                continue
            eid = e.get("episode_id")
            if check.string(eid, path + ".episode_id"):
                check.require(eid not in seen, path, "duplicate episode ID")
                seen.add(eid)
            _episode(check, e, path, split)
    return check.errors


def validate_records(episodes, ground_truth, *, split="development", pilot=False, review_status="draft"):
    """Validate submitted structure/references, without deriving constraint states."""
    check = Checks()
    check.choice(split, {"development", "heldout"}, "split")
    check.choice(review_status, {"draft", "approved"}, "review_status")
    if pilot:
        check.require(split == "development" and review_status == "draft", "pilot", "pilot requires development drafts")
    indexes = []
    for label, records in (("episodes", episodes), ("ground_truth", ground_truth)):
        index = {}
        if not check.array(records, label):
            indexes.append(index)
            continue
        check.require(bool(records), label, "empty dataset")
        if pilot:
            check.require(len(records) == 4, label, "must contain exactly four Development records")
        for position, record in enumerate(records, 1):
            path = f"{label}[{position}]"
            if not check.require(isinstance(record, dict), path, "must be an object"):
                continue
            episode_id = record.get("episode_id")
            if check.string(episode_id, path + ".episode_id"):
                check.require(episode_id not in index, path, "duplicate episode ID")
                index[episode_id] = record
        if pilot:
            check.require(set(index) == PILOT_IDS, label, "IDs must be exactly DEV-001, DEV-002, DEV-003, DEV-004")
        indexes.append(index)
    episode_index, truth_index = indexes
    check.require(episode_index.keys() == truth_index.keys(), "dataset", "episode / Ground Truth correspondence mismatch")
    turns_by_id = {key: _episode(check, value, f"episodes.{key}", split) for key, value in episode_index.items()}
    for key, record in truth_index.items():
        _truth(check, record, turns_by_id.get(key, {}), f"ground_truth.{key}", review_status)
    return check.errors


def validate_files(episodes_path, ground_truth_path, **kwargs):
    episodes, episode_errors = read_jsonl(episodes_path)
    truth, truth_errors = read_jsonl(ground_truth_path)
    return episode_errors + truth_errors + validate_records(episodes, truth, **kwargs)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--episodes", required=True, type=Path)
    parser.add_argument("--ground-truth", required=True, type=Path)
    parser.add_argument("--split", choices=["development", "heldout"], default="development")
    parser.add_argument("--review-status", choices=["draft", "approved"], default="draft")
    parser.add_argument("--pilot", action="store_true", help="Check original four DEV draft IDs")
    args = parser.parse_args(argv)
    episodes, errors = read_jsonl(args.episodes)
    labels, label_errors = read_jsonl(args.ground_truth)
    errors += label_errors + validate_records(episodes, labels, split=args.split, pilot=args.pilot,
                                             review_status=args.review_status)
    if errors:
        print(f"FAIL: {len(errors)} structural error(s)", file=sys.stderr)
        for error in errors:
            print("- " + error, file=sys.stderr)
        return 1
    print(f"PASS: {len(episodes)} {args.split} episodes and {len(labels)} {args.review_status} labels passed structural validation.")
    print("Semantic correctness is NOT verified by structural checks.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
