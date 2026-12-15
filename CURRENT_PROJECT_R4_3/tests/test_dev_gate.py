"""Tests create disposable, clearly fictitious authorizations. Never contact the API."""
import contextlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from src import dev_gate as gate, experiment_runner as runner
from src.ollama_client import fingerprint


class FreezeTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name)
        self.cfg=runner.load_config(gate.CONFIG)
        # The legacy launcher and redundant R3 guides are not distribution dependencies.
        bound=patch.object(gate,"BOUND",tuple(n for n in gate.BOUND if (gate.BASE/n).is_file()))
        bound.start()
        self.addCleanup(bound.stop)
        self.plan,self.blob=gate.prepare()
        self.stack=contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        for name in ("PLAN","RELEASE"):
            self.stack.enter_context(patch.object(gate,name,self.folder/name))
        gate.PLAN.write_bytes(gate.encode(self.plan))
        self.evidence=dict(date="fixture",source="synthetic",statement="TEST ONLY",
                           owner_gt_fields_approved=True,protocol_freeze_approved=True,budget_checked=True,
                           proposal_sha256=gate.sha(gate.PLAN))

    def test_generic_refuses_full_draft_before_client_or_output(self):
        cfg=runner.load_config(gate.ROOT/"configs/protocol_v1_dev.json")
        cfg["output_dir"]=str(self.folder/"forbidden")
        with patch("src.experiment_runner.create_model_client") as client,self.assertRaisesRegex(ValueError,"LOCKED"):
            runner.execute_run(cfg)
        client.assert_not_called()
        self.assertFalse(Path(cfg["output_dir"]).exists())

    def test_story_approval_alone_cannot_issue(self):
        for field in self.evidence:
            with self.subTest(field=field),self.assertRaises(ValueError):
                gate.issue({k:v for k,v in self.evidence.items() if k!=field})
        self.assertFalse(gate.RELEASE.exists())

    def test_only_review_status_changes_and_digest_binds(self):
        labels=runner.read_records(gate.DATA/"ground_truth.jsonl")
        projection=[json.loads(line) for line in self.blob.splitlines()]
        self.assertEqual(projection,[dict(r,review_status="approved") for r in labels])
        self.assertEqual(fingerprint(projection),self.plan["projected_label_content_sha256"])
        self.assertTrue(all(r["review_status"]=="draft" for r in labels))

    def test_release_and_protocol_tamper(self):
        # Keep all generated files outside the real project.
        mock_copy=self.folder/"copy"
        with patch.object(gate,"COPY",mock_copy),patch.object(gate,"checked_config"):
            gate.issue(self.evidence)
            self.assertEqual(gate.authorize(self.cfg)["frozen_label_bytes_sha256"],gate.sha(mock_copy))
            with self.assertRaises(ValueError):
                gate.issue(self.evidence)
            mock_copy.write_bytes(self.blob+b" ")
            with self.assertRaises(ValueError):
                gate.authorize(self.cfg)
            mock_copy.unlink()
            gate.verify_frozen(self.cfg,self.plan["protocol"])  # No generation-time label file access.
            edited=dict(self.plan["protocol"],tools_sha256="changed")
            with self.assertRaises(ValueError):
                gate.verify_frozen(self.cfg,edited)
            gate.PLAN.write_bytes(gate.encode(self.plan)+b" ")
            with self.assertRaises(ValueError):
                gate.verify_frozen(self.cfg,self.plan["protocol"])

    def test_drift_in_profile_rejected(self):
        for key,val in (("review_status","draft"),("disable_thinking",False),("model","other"),
                        ("episode_ids",gate.IDS[:-1]),("expected_response_model","wrong")):
            with self.subTest(key=key),self.assertRaises(ValueError):
                gate.checked_config(dict(self.cfg,**{key:val}))

    def test_interactive_approval_is_explicit_and_bound(self):
        with patch("sys.stdin.isatty",return_value=True),patch.object(gate,"COPY",self.folder/"fake-target"),patch.object(gate,"checked_config"),patch("builtins.print"),patch.object(gate,"issue") as issue:
            for decision in ("","yes","新增八张通过","APPROVE HELDOUT"):
                with patch("builtins.input",return_value=decision),self.assertRaises(ValueError):
                    gate.interactive_release()
            issue.assert_not_called()
            with patch("builtins.input",return_value="APPROVE DEV12"):
                gate.interactive_release()
            issue.assert_called_once()
            self.assertEqual(issue.call_args[0][0]["proposal_sha256"],gate.sha(gate.PLAN))

    def test_noninteractive_approval_denied(self):
        with patch("sys.stdin.isatty",return_value=False),patch.object(gate,"issue") as issue,self.assertRaises(ValueError):
            gate.interactive_release()
        issue.assert_not_called()
