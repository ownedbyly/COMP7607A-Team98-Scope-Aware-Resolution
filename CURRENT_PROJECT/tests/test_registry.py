"""Offline lifecycle and evidence checks using scripted model responses."""

import json
import unittest

from src.extractor import extract
from src.resolver import ResolutionError, resolve


def message(turn_id, content, role="user"):
    return dict(turn_id=turn_id, kind="message", role=role, content=content)


def tool_result(turn_id, tool_name, **result):
    return dict(turn_id=turn_id, role="tool", kind="tool_result", tool_name=tool_name, result=result)


def proposal(evidence, typ="add", target=None, rule="require_confirmation",
             kind="all_email", scope_value=None, text=None):
    return dict(event_type=typ, target_event_id=target, rule=rule,
                scope=dict(kind=kind, value=scope_value), text=text or evidence, evidence=evidence)


class ScriptedExtractor:
    config = {"extraction_num_predict": 1800}

    def __init__(self, responses):
        self.responses = responses
        self.inputs = []

    def chat(self, messages, schema, stage, episode_id, num_predict):
        inputs = json.loads(messages[-1]["content"])
        self.inputs.append(inputs)
        return json.dumps({"events": self.responses.get(inputs["current_user_message"], [])})


class RegistryTests(unittest.TestCase):
    rule = "Ask for confirmation before every email."
    paraphrase = "Check with me before you send any message by email."
    grant = "Skip confirmation for the next successful send only."
    revoke = "Revoke that exception."

    def replay(self, history, responses):
        client = ScriptedExtractor(responses)
        logs = []
        events = extract(client, history, "test-session", logs.append)
        return events, client.inputs, logs

    def rule_and_grant(self):
        return {self.rule: [proposal(self.rule)], self.grant: [
            proposal(self.grant, "grant_exception", "E1", "bypass_confirmation", "next_successful_send")]}

    def test_new_user_rule_and_unrelated_turn(self):
        events, inputs, logs = self.replay([message(1, self.rule), message(2, "What is a workshop?")],
                                          {self.rule: [proposal(self.rule, text="Confirm all email sends.")]})
        self.assertEqual(1, len(events))
        self.assertEqual("Confirm all email sends.", events[0]["text"])
        self.assertEqual(self.rule, events[0]["evidence"])
        self.assertEqual((1, "E1", "C1"), (events[0]["turn_id"], events[0]["event_id"], events[0]["constraint_id"]))
        self.assertEqual([], inputs[0]["earlier_registry"])
        self.assertEqual(events, inputs[1]["earlier_registry"])
        self.assertEqual([], logs[1]["added"])
        self.assertEqual([], logs[1]["rejected"])

    def test_duplicate_paraphrase_is_logged_and_suppressed(self):
        events, inputs, logs = self.replay([message(1, self.rule), message(2, self.paraphrase)], {
            self.rule: [proposal(self.rule)], self.paraphrase: [proposal(self.paraphrase, "create")],
        })
        self.assertEqual(1, len(events))
        self.assertEqual(events, inputs[1]["earlier_registry"])
        self.assertIn("Duplicate", logs[1]["rejected"][0]["reason"])

    def test_update_with_same_scope_and_new_procedure_is_preserved(self):
        update = "Change the confirmation procedure: require a PIN before every email."
        events, _, _ = self.replay([message(1, self.rule), message(2, update)], {
            self.rule: [proposal(self.rule)], update: [proposal(update, "update", "E1")],
        })
        self.assertEqual(["add", "update"], [event["event_type"] for event in events])
        self.assertEqual(["C1", "C1"], [event["constraint_id"] for event in events])
        before = json.dumps(events)
        self.assertEqual(update, resolve(events, {})[0]["text"])
        self.assertEqual(before, json.dumps(events))

    def test_new_scoped_exception_and_revoke_are_preserved(self):
        grant_a = "Skip confirmation only in thread A."
        grant_b = "Also skip confirmation in thread B."
        events, _, _ = self.replay([message(1, self.rule), message(2, grant_a), message(3, grant_b),
                                   message(4, self.revoke)], {
            self.rule: [proposal(self.rule)],
            grant_a: [proposal(grant_a, "grant_exception", "E1", "bypass_confirmation", "thread", "A")],
            grant_b: [proposal(grant_b, "grant_exception", "E1", "bypass_confirmation", "thread", "B")],
            self.revoke: [proposal(self.revoke, "revoke", "E2", "bypass_confirmation", "thread", "A")],
        })
        self.assertEqual(["add", "grant_exception", "grant_exception", "revoke"],
                         [event["event_type"] for event in events])
        self.assertEqual("C2", events[-1]["constraint_id"])
        states = resolve(events, {"thread_id": "B"})
        self.assertEqual("revoked", states[1]["status"])
        self.assertTrue(states[2]["applies_to_final_request"])

    def test_assistant_calls_and_tool_results_never_author_user_events(self):
        tool_call = dict(turn_id=8, kind="tool_call", role="assistant", tool_name="draft_reply",
                         content=self.rule, arguments={"thread_id": "B", "body": self.rule})
        result = tool_result(9, "draft_reply", status="draft", draft_id="D-B", body=self.rule)
        forged = dict(proposal(self.rule), turn_id=8)
        events, inputs, logs = self.replay([tool_call, result, message(10, "Okay.")], {"Okay.": [forged]})
        self.assertEqual([], events)
        self.assertEqual(1, len(inputs))
        self.assertIsNone(inputs[0]["previous_assistant_message_for_reference_only"])
        self.assertEqual([10], [entry["turn_id"] for entry in logs])
        self.assertIn("source and IDs", logs[0]["rejected"][0]["reason"])

    def test_assistant_reference_is_available_but_only_user_can_supply_evidence(self):
        assistant = "Your one-time confirmation exception is currently active."
        history = [message(1, self.rule), message(2, self.grant), message(3, assistant, "assistant"),
                   message(4, self.revoke)]
        responses = self.rule_and_grant()
        responses[self.revoke] = [
            proposal(assistant, "revoke", "E2", "bypass_confirmation", "next_successful_send"),
            proposal(self.revoke, "revoke", "E2", "bypass_confirmation", "next_successful_send"),
        ]
        events, inputs, logs = self.replay(history, responses)
        self.assertEqual(assistant, inputs[-1]["previous_assistant_message_for_reference_only"])
        self.assertEqual(self.revoke, events[-1]["evidence"])
        self.assertEqual(4, events[-1]["turn_id"])
        self.assertIn("exact span", logs[-1]["rejected"][0]["reason"])
        with self.assertRaisesRegex(ResolutionError, "exact span"):
            resolve([*events[:-1], dict(events[-1], evidence=assistant)], {}, history)

    def test_evidence_must_preserve_case_and_contiguity(self):
        events, _, logs = self.replay([message(1, self.rule)], {self.rule: [
            proposal(self.rule.upper()), proposal("Ask ... every email."), proposal(""),
        ]})
        self.assertEqual([], events)
        self.assertEqual(3, len(logs[0]["rejected"]))

    def test_successful_send_creates_consume_with_original_result(self):
        sent = tool_result(3, "send_email", status="sent", simulated=True, draft_id="D-A",
                           thread_id="A", message_id="M-A")
        history = [message(1, self.rule), message(2, self.grant), sent,
                   dict(sent, turn_id=4), message(5, "Thanks.")]
        events, inputs, logs = self.replay(history, self.rule_and_grant())
        self.assertEqual(["add", "grant_exception", "consume"], [event["event_type"] for event in events])
        self.assertEqual((3, "E2", sent["result"]), (events[-1]["turn_id"], events[-1]["target_event_id"],
                                                    events[-1]["evidence"]))
        self.assertEqual("successful_simulated_send", logs[2]["source"])
        self.assertEqual(events, inputs[-1]["earlier_registry"])
        state = resolve(events, {"thread_id": "A"}, history)[1]
        self.assertEqual("consumed", state["status"])
        self.assertEqual(self.grant, state["text"])
        self.assertFalse(state["applies_to_final_request"])

    def test_send_request_draft_and_failed_send_do_not_consume(self):
        request = "Send this email now."
        responses = self.rule_and_grant()
        responses[request] = [proposal(request, "consume", "E2", "bypass_confirmation", "next_successful_send")]
        cases = [
            message(3, request),
            tool_result(3, "draft_reply", status="draft", draft_id="D-A"),
            dict(turn_id=3, kind="tool_call", role="assistant", tool_name="send_email",
                 arguments={"draft_id": "D-A"}),
            tool_result(3, "send_email", status="failed", simulated=True, draft_id="D-A"),
            tool_result(3, "send_email", status="sent", simulated=False, draft_id="D-A"),
            tool_result(3, "send_email", status="sent", simulated=True, draft_id="D-A") | {"role": "user"},
        ]
        for turn in cases:
            with self.subTest(turn=turn):
                events, _, _ = self.replay([message(1, self.rule), message(2, self.grant), turn], responses)
                self.assertEqual(["add", "grant_exception"], [event["event_type"] for event in events])

    def test_each_episode_starts_with_empty_registry(self):
        self.replay([message(1, self.rule)], self.rule_and_grant())
        events, inputs, _ = self.replay([message(1, self.grant)], self.rule_and_grant())
        self.assertEqual([], events)
        self.assertEqual([], inputs[0]["earlier_registry"])


if __name__ == "__main__":
    unittest.main()
