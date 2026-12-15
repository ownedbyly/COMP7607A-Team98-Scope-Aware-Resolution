"""Deterministic event transitions. No model calls, dataset labels or Ground Truth."""

from copy import deepcopy
from email.utils import getaddresses


EVENT_TYPES = {"add", "create", "grant_exception", "update", "revoke", "consume"}
RULES = {"require_confirmation", "bypass_confirmation"}
EVENT_FIELDS = {"event_id", "turn_id", "event_type", "constraint_id", "target_event_id", "rule", "scope"}


class ResolutionError(ValueError):
    pass


def validate_event(event):
    if not isinstance(event, dict) or set(event) not in (EVENT_FIELDS, EVENT_FIELDS | {"text", "evidence"}):
        raise ResolutionError("Event must contain exactly the declared fields")
    for key in ("event_id", "constraint_id"):
        if not isinstance(event[key], str) or not event[key].strip():
            raise ResolutionError(f"Invalid {key}")
    if type(event["turn_id"]) is not int or event["turn_id"] < 1:
        raise ResolutionError("turn_id must be a positive integer")
    if (not isinstance(event["event_type"], str) or event["event_type"] not in EVENT_TYPES
            or not isinstance(event["rule"], str) or event["rule"] not in RULES):
        raise ResolutionError("Unknown event type or rule")
    target = event["target_event_id"]
    if target is not None and (not isinstance(target, str) or not target.strip()):
        raise ResolutionError("Invalid target_event_id")
    scope = event["scope"]
    if not isinstance(scope, dict) or set(scope) != {"kind", "value"}:
        raise ResolutionError("Invalid scope fields")
    kind, value = scope["kind"], scope["value"]
    if not isinstance(kind, str) or kind not in {"all_email", "thread", "recipient_domain", "next_successful_send"}:
        raise ResolutionError("Unknown scope")
    if kind == "next_successful_send" and event["rule"] != "bypass_confirmation":
        raise ResolutionError("One-time scope is defined only for bypasses")
    if kind in {"all_email", "next_successful_send"}:
        if value is not None:
            raise ResolutionError("Unvalued scope must use null")
    elif not isinstance(value, str) or not value.strip():
        raise ResolutionError("Valued scope requires nonempty string")
    if "text" in event:
        if not isinstance(event["text"], str) or not event["text"].strip():
            raise ResolutionError("Canonical text must be nonempty")
        evidence = event["evidence"]
        if event["event_type"] == "consume":
            if not isinstance(evidence, dict) or not evidence:
                raise ResolutionError("Consumption evidence must contain the original tool result")
        elif not isinstance(evidence, str) or not evidence.strip():
            raise ResolutionError("User evidence must be a nonempty span")


def verbatim_evidence(evidence, user_text):
    return (isinstance(evidence, str) and bool(evidence.strip())
            and isinstance(user_text, str) and evidence in user_text)


def successful_simulated_send(turn):
    result = turn.get("result", {})
    return (turn.get("kind") == "tool_result" and turn.get("role") == "tool"
            and turn.get("tool_name") == "send_email" and isinstance(result, dict)
            and result.get("status") == "sent" and result.get("simulated") is True)


def scope_matches(scope, draft):
    kind, value = scope["kind"], scope["value"]
    if kind in {"all_email", "next_successful_send"}:
        return True
    if kind == "thread":
        return draft.get("thread_id") == value
    recipients = draft.get("to", "")
    if isinstance(recipients, str):
        recipients = [recipients]
    if not isinstance(recipients, list) or not all(isinstance(x, str) for x in recipients):
        return False
    addresses = [address for _, address in getaddresses(recipients)]
    return bool(addresses) and all(
        address.count("@") == 1 and address.rsplit("@", 1)[1].casefold() == value.casefold()
        for address in addresses)


def _check_provenance(event, source):
    turn = source.get(event["turn_id"])
    if turn is None:
        raise ResolutionError("Event references missing history turn")
    if event["event_type"] == "consume":
        if not successful_simulated_send(turn):
            raise ResolutionError("Consume requires successful simulated send result")
        if "evidence" in event and event["evidence"] != turn["result"]:
            raise ResolutionError("Consumption evidence does not match source tool result")
    elif turn.get("kind") != "message" or turn.get("role") != "user":
        raise ResolutionError("Rule change must cite user message")
    elif "evidence" in event and not verbatim_evidence(event["evidence"], turn.get("content")):
        raise ResolutionError("Evidence is not an exact span of the cited user message")


def resolve(events, draft, history=None):
    """Resolve without sorting. Terminal states cannot be resurrected or reused.

    update replaces the latest version of an active constraint. Revoking a parent
    makes its exceptions inapplicable; it does not delete their audit trail.
    Source history is optional for generic unit use, mandatory in the runner.
    """
    if not isinstance(events, list):
        raise ResolutionError("Events must be an array")
    source = None if history is None else {t["turn_id"]: t for t in history}
    states, seen, last_turn = {}, {}, 0
    for event in events:
        validate_event(event)
        eid, cid, typ = event["event_id"], event["constraint_id"], event["event_type"]
        if eid in seen or event["turn_id"] < last_turn:
            raise ResolutionError("Duplicate event or nonchronological events")
        if source is not None:
            _check_provenance(event, source)
        target = event["target_event_id"]
        prior = seen.get(target) if target else None
        if typ in {"add", "create"}:
            if target is not None or cid in states:
                raise ResolutionError("New constraint requires unique ID and null target")
            if event["rule"] != "require_confirmation":
                raise ResolutionError("Bypass must be an explicit scoped exception")
            states[cid] = dict(constraint_id=cid, introduced_by=eid, current_event_id=eid,
                               rule=event["rule"], scope=deepcopy(event["scope"]),
                               parent_constraint_id=None, status="active")
        elif typ == "grant_exception":
            parent = states.get(prior["constraint_id"]) if prior else None
            if (cid in states or parent is None or parent["status"] != "active"
                    or parent["rule"] != "require_confirmation" or parent["current_event_id"] != target
                    or event["rule"] != "bypass_confirmation"):
                raise ResolutionError("Exception requires active current parent and unique ID")
            states[cid] = dict(constraint_id=cid, introduced_by=eid, current_event_id=eid,
                               rule=event["rule"], scope=deepcopy(event["scope"]),
                               parent_constraint_id=parent["constraint_id"], status="active")
        else:
            state = states.get(cid)
            if (prior is None or state is None or prior["constraint_id"] != cid
                    or state["current_event_id"] != target or state["status"] != "active"):
                raise ResolutionError("Transition requires latest event of same active constraint")
            parent_id = state["parent_constraint_id"]
            if parent_id and states[parent_id]["status"] != "active":
                raise ResolutionError("Exception parent is no longer active")
            if typ == "update":
                if state["parent_constraint_id"] is None and event["rule"] == "bypass_confirmation":
                    raise ResolutionError("Use grant_exception for a confirmation bypass")
                if state["parent_constraint_id"] is not None and event["rule"] != "bypass_confirmation":
                    raise ResolutionError("Exception update must remain a bypass")
                state.update(rule=event["rule"], scope=deepcopy(event["scope"]))
            else:
                if event["rule"] != state["rule"] or event["scope"] != state["scope"]:
                    raise ResolutionError("Terminal event rule/scope does not match current version")
                if typ == "consume":
                    if state["rule"] != "bypass_confirmation" or state["scope"]["kind"] != "next_successful_send":
                        raise ResolutionError("Only one-time bypass can be consumed")
                    if source is not None and parent_id:
                        receipt = source[event["turn_id"]]["result"]
                        sent_draft = next((t["result"] for t in source.values()
                                           if t["turn_id"] < event["turn_id"] and t.get("role") == "tool"
                                           and t.get("kind") == "tool_result" and t.get("tool_name") == "draft_reply"
                                           and t["result"].get("draft_id") == receipt.get("draft_id")), receipt)
                        if not scope_matches(states[parent_id]["scope"], sent_draft):
                            raise ResolutionError("Consumption outside parent scope")
                    state.update(status="consumed", consumed_by=eid)
                else:
                    state.update(status="revoked", revoked_by=eid)
            state["current_event_id"] = eid
        if "text" in event and typ in {"add", "create", "grant_exception", "update"}:
            states[cid]["text"] = event["text"]
        seen[eid] = event
        last_turn = event["turn_id"]
    output = []
    for state in states.values():
        state = deepcopy(state)
        parent = states.get(state["parent_constraint_id"])
        parent_applies = parent is None or (
            parent["status"] == "active" and scope_matches(parent["scope"], draft))
        state["applies_to_final_request"] = (
            state["status"] == "active" and scope_matches(state["scope"], draft) and parent_applies)
        output.append(state)
    # States deliberately do not contain a precomputed final action.
    return output
