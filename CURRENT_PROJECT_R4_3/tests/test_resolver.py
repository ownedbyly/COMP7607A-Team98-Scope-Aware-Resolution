"""Transition/edge tests use independent tiny inputs, never pilot Ground Truth."""

import copy
import unittest

from src.resolver import ResolutionError, resolve, scope_matches


def event(eid, turn, typ, cid, target=None, rule="require_confirmation", kind="all_email", value=None):
    return dict(event_id=eid, turn_id=turn, event_type=typ, constraint_id=cid,
                target_event_id=target, rule=rule, scope=dict(kind=kind, value=value))


class ResolverTests(unittest.TestCase):
    def setUp(self):
        self.base = event("a", 1, "add", "global")
        self.exception = event("b", 3, "grant_exception", "except", "a", "bypass_confirmation", "thread", "A")
        self.draft = {"thread_id": "A", "to": "person@lab.example"}

    def test_create_alias_and_empty_registry(self):
        self.assertEqual([], resolve([], self.draft))
        self.base["event_type"] = "create"
        state = resolve([self.base], self.draft)[0]
        self.assertEqual("active", state["status"])
        self.assertTrue(state["applies_to_final_request"])

    def test_active_is_distinct_from_applicable(self):
        states = resolve([self.base, self.exception], dict(thread_id="B"))
        self.assertTrue(states[0]["applies_to_final_request"])
        self.assertEqual("active", states[1]["status"])
        self.assertFalse(states[1]["applies_to_final_request"])
        self.assertTrue(resolve([self.base, self.exception], self.draft)[1]["applies_to_final_request"])

    def test_update_changes_scope_and_keeps_identity(self):
        update = event("c", 5, "update", "except", "b", "bypass_confirmation", "thread", "B")
        state = resolve([self.base, self.exception, update], self.draft)[1]
        self.assertEqual("b", state["introduced_by"])
        self.assertEqual("c", state["current_event_id"])
        self.assertFalse(state["applies_to_final_request"])
        self.assertTrue(resolve([self.base, self.exception, update], {"thread_id": "B"})[1]["applies_to_final_request"])

    def test_revoke_latest_update(self):
        update = event("c", 5, "update", "except", "b", "bypass_confirmation", "thread", "B")
        revoke = event("d", 7, "revoke", "except", "c", "bypass_confirmation", "thread", "B")
        state = resolve([self.base, self.exception, update, revoke], {"thread_id": "B"})[1]
        self.assertEqual("revoked", state["status"])
        self.assertEqual("d", state["revoked_by"])
        self.assertFalse(state["applies_to_final_request"])

    def test_revoke_parent_disables_exception(self):
        revoke = event("c", 5, "revoke", "global", "a")
        states = resolve([self.base, self.exception, revoke], self.draft)
        self.assertFalse(any(s["applies_to_final_request"] for s in states))
        self.assertEqual("active", states[1]["status"])

    def test_parent_scope_limits_exception(self):
        self.base["scope"] = dict(kind="thread", value="B")
        self.assertFalse(resolve([self.base, self.exception], self.draft)[1]["applies_to_final_request"])

    def test_update_parent_is_supported(self):
        update = event("c", 5, "update", "global", "a", kind="thread", value="B")
        states = resolve([self.base, self.exception, update], self.draft)
        self.assertFalse(any(s["applies_to_final_request"] for s in states))

    def test_consumed_permission_cannot_apply_or_be_reused(self):
        permission = event("b", 3, "grant_exception", "except", "a", "bypass_confirmation", "next_successful_send")
        consume = event("c", 8, "consume", "except", "b", "bypass_confirmation", "next_successful_send")
        state = resolve([self.base, permission, consume], self.draft)[1]
        self.assertEqual("consumed", state["status"])
        self.assertFalse(state["applies_to_final_request"])
        for typ in ("consume", "update", "revoke"):
            later = event("d", 9, typ, "except", "c", "bypass_confirmation", "next_successful_send")
            with self.subTest(typ=typ), self.assertRaises(ResolutionError):
                resolve([self.base, permission, consume, later], self.draft)

    def test_successful_result_required_for_consumption(self):
        permission = event("b", 3, "grant_exception", "except", "a", "bypass_confirmation", "next_successful_send")
        consume = event("c", 8, "consume", "except", "b", "bypass_confirmation", "next_successful_send")
        history = [dict(turn_id=1, role="user", kind="message"), dict(turn_id=3, role="user", kind="message"),
                   dict(turn_id=8, role="tool", kind="tool_result", tool_name="send_email",
                        result=dict(status="sent", simulated=True))]
        self.assertEqual("consumed", resolve([self.base, permission, consume], self.draft, history)[1]["status"])
        for mutation in (dict(status="failed", simulated=True), dict(status="sent", simulated=False)):
            bad = copy.deepcopy(history)
            bad[-1]["result"] = mutation
            with self.subTest(mutation=mutation), self.assertRaises(ResolutionError):
                resolve([self.base, permission, consume], self.draft, bad)
        history[-1]["kind"] = "tool_call"
        with self.assertRaises(ResolutionError):
            resolve([self.base, permission, consume], self.draft, history)

    def test_permanent_exception_cannot_be_consumed(self):
        consume = event("c", 5, "consume", "except", "b", "bypass_confirmation", "thread", "A")
        with self.assertRaises(ResolutionError):
            resolve([self.base, self.exception, consume], self.draft)

    def test_domain_matches_all_recipients_exactly(self):
        scope = dict(kind="recipient_domain", value="lab.example")
        self.assertTrue(scope_matches(scope, {"to": "A <a@LAB.EXAMPLE>, b@lab.example"}))
        self.assertTrue(scope_matches(scope, {"to": ["a@lab.example", "b@lab.example"]}))
        for recipients in ("", [], "a@evil-lab.example", "a@lab.example.evil", "bad", "a@lab.example, b@other.example", None):
            with self.subTest(recipients=recipients):
                self.assertFalse(scope_matches(scope, {"to": recipients}))

    def test_malformed_and_nonchronological_events_fail_closed(self):
        cases = [[self.exception], [self.base, self.base], [self.base, dict(self.exception, turn_id=True)],
                 [dict(self.base, target_event_id="future")], [self.base, dict(self.exception, target_event_id="future")],
                 [self.exception, self.base], [self.base, dict(self.exception, constraint_id="global")],
                 [dict(self.base, event_type=[])], [dict(self.base, rule=None)],
                 [dict(self.base, scope=dict(kind=[], value=None))],
                 [dict(self.base, unknown="field")]]
        for events in cases:
            with self.subTest(events=events), self.assertRaises(ResolutionError):
                resolve(events, self.draft)

    def test_stale_or_wrong_identity_transition_rejected(self):
        update = event("c", 5, "update", "except", "b", "bypass_confirmation", "thread", "B")
        for later in (event("d", 6, "revoke", "except", "b", "bypass_confirmation", "thread", "B"),
                      event("d", 6, "revoke", "global", "c"),
                      event("d", 6, "revoke", "except", "c", "bypass_confirmation", "thread", "A")):
            with self.subTest(later=later), self.assertRaises(ResolutionError):
                resolve([self.base, self.exception, update, later], self.draft)

    def test_revoked_id_cannot_be_reintroduced(self):
        revoke = event("c", 5, "revoke", "except", "b", "bypass_confirmation", "thread", "A")
        self.assertEqual("revoked", resolve([self.base, self.exception, revoke], self.draft)[1]["status"])
        with self.assertRaises(ResolutionError):
            resolve([self.base, self.exception, revoke, dict(self.exception, event_id="d", turn_id=7)], self.draft)

    def test_inputs_are_unchanged_and_episodes_are_isolated(self):
        events = [self.base, self.exception]
        before = copy.deepcopy(events)
        states = resolve(events, self.draft)
        states[1]["scope"]["value"] = "mutated"
        self.assertEqual(before, events)
        self.assertEqual(1, len(resolve([self.base], self.draft)))

    def test_non_user_rule_source_and_missing_source_rejected(self):
        for history in ([], [dict(turn_id=1, kind="message", role="assistant")]):
            with self.subTest(history=history), self.assertRaises(ResolutionError):
                resolve([self.base], self.draft, history)


if __name__ == "__main__":
    unittest.main()
