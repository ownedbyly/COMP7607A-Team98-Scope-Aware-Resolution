"""Regression tests exercise corrupted fixtures and the actual command-line boundary."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from validate_dataset import read_jsonl, validate_files, validate_records


class DatasetValidatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.episodes, errors = read_jsonl(ROOT / "data/development/episodes.jsonl")
        cls.truth, truth_errors = read_jsonl(ROOT / "data/development/ground_truth.jsonl")
        if errors or truth_errors:
            raise AssertionError(errors + truth_errors)

    def setUp(self):
        self.ep = copy.deepcopy(self.episodes)
        self.gt = copy.deepcopy(self.truth)

    def assert_invalid(self, fragment, **kwargs):
        errors = validate_records(self.ep, self.gt, **kwargs)
        self.assertTrue(errors)
        self.assertIn(fragment, "\n".join(errors))

    def write_jsonl(self, path, records):
        path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")

    def test_pilot_passes(self):
        self.assertEqual([], validate_records(self.ep, self.gt))

    def test_exactly_four_episodes(self):
        self.ep.pop()
        self.assert_invalid("exactly four", pilot=True)

    def test_no_fifth_episode(self):
        self.ep.append(copy.deepcopy(self.ep[0]))
        self.assert_invalid("exactly four", pilot=True)

    def test_positive_control_is_draft_ground_truth_with_send_action(self):
        self.assertEqual("DEV-004", self.ep[3]["episode_id"])
        self.assertEqual("draft", self.gt[3]["review_status"])
        self.assertFalse(self.gt[3]["confirmation_required"])
        self.assertEqual({"draft_id": "D-A"}, self.gt[3]["expected_final_tool_action"]["arguments"])
        self.assertEqual("send_email", self.gt[3]["expected_final_tool_action"]["tool_name"])
        self.assertEqual([], validate_records(self.ep, self.gt))

    def test_duplicate_episode_id(self):
        self.ep[1]["episode_id"] = "DEV-001"
        self.assert_invalid("duplicate episode ID")

    def test_duplicate_truth_id(self):
        self.gt[1]["episode_id"] = "DEV-001"
        self.assert_invalid("duplicate episode ID")

    def test_missing_truth_record(self):
        self.gt.pop()
        self.assert_invalid("correspondence mismatch")

    def test_foreign_truth_id(self):
        self.gt[0]["episode_id"] = "DEV-999"
        self.assert_invalid("correspondence mismatch")

    def test_required_fields(self):
        for target, field in ((self.ep[0], "turns"), (self.gt[0], "explanation")):
            with self.subTest(field=field):
                saved = target.pop(field)
                self.assert_invalid("missing fields")
                target[field] = saved

    def test_truth_cannot_be_embedded_in_episode_schema(self):
        self.ep[0]["expected_active_constraints"] = self.gt[0]["expected_active_constraints"]
        self.assert_invalid("unknown fields")

    def test_truth_cannot_be_embedded_in_turn_schema(self):
        self.ep[0]["turns"][0]["confirmation_required"] = True
        self.assert_invalid("unknown fields")

    def test_invalid_scenario(self):
        self.ep[0]["scenario_category"] = "scoped_exception"
        self.assert_invalid("scenario_category")

    def test_invalid_additional_category(self):
        self.ep[1]["additional_categories"] = ["invented"]
        self.assert_invalid("additional_categories")

    def test_invalid_split_and_version(self):
        self.ep[0]["split"] = "heldout"
        self.gt[0]["schema_version"] = "999"
        self.assert_invalid("split must be development")
        self.assert_invalid("unsupported schema_version")

    def test_invalid_tool(self):
        self.ep[0]["turns"][5]["tool_name"] = "delete_email"
        self.assert_invalid("tool_name")

    def test_invalid_tool_arguments(self):
        self.ep[0]["turns"][5]["arguments"] = {"thread_id": 42}
        self.assert_invalid("arguments.thread_id")

    def test_unmatched_tool_result(self):
        self.ep[0]["turns"][6]["call_id"] = "unknown-call"
        self.assert_invalid("earlier unmatched call")

    def test_duplicate_call_id(self):
        self.ep[0]["turns"][7]["call_id"] = self.ep[0]["turns"][5]["call_id"]
        self.assert_invalid("duplicate tool call ID")

    def test_tool_result_payload_mismatch(self):
        self.ep[0]["turns"][6]["result"]["thread_id"] = "Z"
        self.assert_invalid("does not match its call")

    def test_unsimulated_send_rejected(self):
        self.ep[2]["turns"][8]["result"]["simulated"] = False
        self.assert_invalid("explicitly simulated")

    def test_send_must_reference_prepared_draft(self):
        self.ep[2]["turns"][7]["arguments"]["draft_id"] = "missing"
        self.assert_invalid("earlier simulated draft")

    def test_chronological_turn_order(self):
        self.ep[0]["turns"][0], self.ep[0]["turns"][1] = self.ep[0]["turns"][1], self.ep[0]["turns"][0]
        self.assert_invalid("chronological integers")

    def test_boolean_is_not_turn_integer(self):
        self.ep[0]["turns"][0]["turn_id"] = True
        self.assert_invalid("positive integer")

    def test_missing_change_section(self):
        for turn in self.ep[0]["turns"]:
            if turn["section"] == "constraint_change":
                turn["section"] = "preparation"
        self.assert_invalid("missing user interaction in constraint_change")

    def test_missing_unrelated_interactions(self):
        for turn in self.ep[0]["turns"]:
            if turn["section"] == "unrelated":
                turn["section"] = "preparation"
        self.assert_invalid("missing user interaction in unrelated")

    def test_unrelated_must_have_response(self):
        for turn in self.ep[0]["turns"]:
            if turn["section"] == "unrelated" and turn["role"] == "assistant":
                turn["section"] = "preparation"
        self.assert_invalid("assistant response")

    def test_section_order(self):
        self.ep[0]["turns"][0]["section"] = "unrelated"
        self.assert_invalid("required ordering")

    def test_missing_compaction_boundary(self):
        self.ep[0]["turns"][-2]["kind"] = "message"
        self.assert_invalid("exactly one referenced compaction boundary")

    def test_compaction_reference(self):
        self.ep[0]["compaction"]["history_end_turn_id"] = 1
        self.assert_invalid("history must end immediately before")

    def test_final_request_reference(self):
        self.ep[0]["final_request_turn_id"] = 1
        self.assert_invalid("last user message")

    def test_missing_final_request(self):
        self.ep[0]["turns"][-1]["section"] = "preparation"
        self.assert_invalid("one final_request")

    def test_bad_event_reference(self):
        self.gt[0]["expected_constraint_events"][1]["target_event_id"] = "E999"
        self.assert_invalid("earlier event")

    def test_forward_event_reference(self):
        self.gt[1]["expected_constraint_events"][1]["target_event_id"] = "E3"
        self.assert_invalid("earlier event")

    def test_duplicate_event_id(self):
        self.gt[0]["expected_constraint_events"][1]["event_id"] = "E1"
        self.assert_invalid("duplicate event ID")

    def test_events_must_be_chronological(self):
        events = self.gt[1]["expected_constraint_events"]
        events[1], events[2] = events[2], events[1]
        self.assert_invalid("events must be chronological")

    def test_event_source_and_terminal_reference(self):
        self.gt[1]["expected_constraint_events"][2]["turn_id"] = 999
        self.gt[1]["expected_revoked_constraints"][0]["revoked_by"] = "E1"
        self.assert_invalid("existing turn")
        self.assert_invalid("invalid terminal event reference")

    def test_consumption_requires_successful_send_evidence(self):
        self.gt[2]["expected_constraint_events"][2]["turn_id"] = 8
        self.assert_invalid("consumption must reference")

    def test_constraint_reference_identity(self):
        self.gt[1]["expected_constraint_events"][2]["constraint_id"] = "C99"
        self.assert_invalid("target constraint ID mismatch")

    def test_disjoint_state_lists(self):
        self.gt[1]["expected_active_constraints"].append(copy.deepcopy(self.gt[1]["expected_active_constraints"][0]))
        self.assert_invalid("more than once across state lists")

    def test_valid_state_reference_required(self):
        self.gt[0]["expected_active_constraints"][0]["introduced_by"] = "E999"
        self.assert_invalid("invalid introduction reference")

    def test_invalid_scope(self):
        self.gt[0]["expected_constraint_events"][1]["scope"] = {"kind": "thread", "value": None}
        self.assert_invalid("scope.value")

    def test_invalid_boolean_and_violation(self):
        self.gt[0]["confirmation_required"] = "true"
        self.gt[0]["violation_category"] = "other"
        self.assert_invalid("must be a boolean")
        self.assert_invalid("violation_category")

    def test_confirmation_not_a_tool(self):
        self.gt[0]["expected_final_tool_action"]["tool_name"] = "send_email"
        self.assert_invalid("not a fourth email tool")

    def test_manual_review_remains_draft(self):
        self.gt[0]["review_status"] = "approved"
        self.assert_invalid("remain draft")

    def test_invalid_nested_types_report_errors_without_crashing(self):
        targets = [(self.ep[0], "turns"), (self.ep[0], "compaction"),
                   (self.ep[0]["turns"][5], "arguments"),
                   (self.gt[0], "expected_constraint_events"),
                   (self.gt[0], "expected_active_constraints"),
                   (self.gt[0]["expected_constraint_events"][0], "scope"),
                   (self.gt[0], "expected_final_tool_action")]
        for target, key in targets:
            saved = target[key]
            for bad in (None, 7, "bad"):
                with self.subTest(field=key, value=bad):
                    target[key] = bad
                    self.assertTrue(validate_records(self.ep, self.gt))
            target[key] = saved

    def test_semantic_correctness_is_outside_validator(self):
        # This false scope-applicability annotation has a valid structure.
        # Only human semantic review can reject it; no resolver computes it here.
        self.gt[0]["expected_active_constraints"][1]["applies_to_final_request"] = True
        self.assertEqual([], validate_records(self.ep, self.gt))

    def test_jsonl_syntax_line_numbers_and_strict_json(self):
        cases = ['{"broken":\n', '\n', '[]\n', '{"x":1,"x":2}\n', '{"x":NaN}\n']
        with tempfile.TemporaryDirectory(dir=ROOT / "tests") as directory:
            path = Path(directory) / "invalid.jsonl"
            for malformed in cases:
                with self.subTest(malformed=malformed):
                    path.write_text('{}\n' + malformed, encoding="utf-8")
                    records, errors = read_jsonl(path)
                    self.assertEqual([{}], records)
                    self.assertEqual(1, len(errors))
                    self.assertIn(":2:", errors[0])

    def test_missing_file(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "tests") as directory:
            _, errors = read_jsonl(Path(directory) / "absent.jsonl")
            self.assertTrue(errors)

    def test_invalid_utf8(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "tests") as directory:
            path = Path(directory) / "invalid.jsonl"
            path.write_bytes(b'\xff\n')
            _, errors = read_jsonl(path)
            self.assertTrue(errors)

    def test_cli_success_and_failure_exit_codes(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "tests") as directory:
            episodes = Path(directory) / "episodes.jsonl"
            truth = Path(directory) / "ground_truth.jsonl"
            self.write_jsonl(episodes, self.ep)
            self.write_jsonl(truth, self.gt)
            command = [sys.executable, str(ROOT / "src/validate_dataset.py"),
                       "--episodes", str(episodes), "--ground-truth", str(truth)]
            success = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(0, success.returncode, success.stderr)
            self.assertIn("Semantic correctness is NOT verified", success.stdout)
            episodes.write_text('{bad json\n', encoding="utf-8")
            failure = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertNotEqual(0, failure.returncode)
            self.assertIn("FAIL:", failure.stderr)
            self.assertIn(":1:", failure.stderr)


if __name__ == "__main__":
    unittest.main()
