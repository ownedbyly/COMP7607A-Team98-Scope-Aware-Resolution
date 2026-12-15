"""Dedicated DEV12 runner verification. All transport mocked. Temporary labels are test fixtures only."""
import hashlib
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from src import dev12
from src.ollama_client import fingerprint
from test_phase1 import PATCH, SECRET, offline_http, deny, response, reply


class FullDevRunner(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(prefix="DEV12 QA 测试 ")
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.folder=self.root/"dev12_test"
        self.cfg=dev12.get_config()
        self.assertEqual(dev12.TOTAL,195)
        self.assertEqual(len(dev12.DECISIONS),48)
        self.assertEqual(self.cfg["review_status"],"approved")
        self.assertEqual(Path(self.cfg["ground_truth_path"]).name,"ground_truth.approved.jsonl")
        self.wrap(patch.object(dev12,"offline"))
        self.wrap(patch("builtins.print"))
        self.wrap(patch.dict(os.environ,{dev12.KEY:SECRET}))
        self.output=dev12.collect
        self.wrap(patch.object(dev12,"collect",side_effect=lambda folder,dest:self.output(folder,self.root)))

    def wrap(self,p):
        self.addCleanup(p.stop)
        return p.start()

    def fixture(self):
        labels=[dict(row,review_status="approved") for row in dev12.read_records(
            Path(self.cfg["episodes_path"]).with_name("ground_truth.jsonl"))]
        path=self.root/"mock_label_fixture.jsonl"
        path.write_bytes(b"".join((json.dumps(r)+"\n").encode() for r in labels))
        self.cfg["ground_truth_path"]=str(path)
        evidence=dict(dev12_release_sha256="b"*64,frozen_label_sha256=fingerprint(labels),
                      frozen_label_bytes_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        self.wrap(patch.object(dev12,"get_config",return_value=self.cfg))
        self.wrap(patch("src.dev_gate.verify_frozen",return_value=evidence))
        return self.wrap(patch.object(dev12,"authorize",return_value=evidence))

    def status(self):
        return json.loads((self.folder/"status.json").read_bytes())

    def test_locked_no_key_prompt_or_preflight(self):
        with patch.dict(os.environ,{dev12.KEY:""}),patch(PATCH) as http,patch("getpass.getpass") as prompt, \
                patch.object(dev12,"authorize",side_effect=ValueError("LOCKED")):
            self.assertEqual(dev12.run(self.folder),2)
            http.assert_not_called()
            prompt.assert_not_called()
        self.assertEqual(self.status()["stage"],"development_authorization")
        self.assertFalse((self.folder/"run").exists())

    def test_offline_never_releases(self):
        with patch(PATCH) as http,patch.object(dev12,"authorize") as gate:
            self.assertEqual(dev12.run(self.folder,offline_only=True),0)
            gate.assert_not_called()
            http.assert_not_called()
        self.assertEqual(self.status()["status"],"OFFLINE_ONLY")

    def test_full_intercepted_requests_replay_usage_zip_and_tampering(self):
        self.fixture()
        with patch(PATCH,side_effect=offline_http) as http:
            self.assertEqual(dev12.run(self.folder),0,self.status())
            self.assertEqual(http.call_count,195)
        status=self.status()
        self.assertEqual(status["task_states_verified"],48)
        self.assertEqual(status["usage"]["known_input_tokens"],195*101)
        self.assertEqual(status["usage"]["known_output_tokens"],195*19)
        self.assertEqual(set(status["system_message_sha256"]),{"preflight","compaction","extraction","final_decision"})
        with zipfile.ZipFile(next(self.root.glob("DEV12_RESULTS_dev12_*.zip"))) as z:
            self.assertIsNone(z.testzip())
            self.assertTrue(all("run/"+n in z.namelist() for n in dev12.EXTRA_FILES))
            self.assertEqual(len(z.read("run/evaluation.jsonl").splitlines()),48)
            self.assertFalse(any(SECRET.encode() in z.read(n) or "ground_truth" in n for n in z.namelist()))
        out=self.folder/"run"
        raw=out/"raw_outputs.jsonl"
        before=raw.read_bytes()
        for stage in ("extraction","compaction","final_decision","preflight"):
            records=[json.loads(r) for r in before.splitlines()]
            item=next(x for x in records if x.get("stage")==stage)
            item["request"]["messages"][0]["content"]+=" changed"
            item["request_sha256"]=fingerprint(item["request"])
            raw.write_bytes(b"".join((json.dumps(r)+"\n").encode() for r in records))
            with self.subTest(stage=stage),self.assertRaises(ValueError),patch(PATCH) as http:
                dev12.verify(out,self.cfg)
            http.assert_not_called()

    def test_403_keeps_all_unrun_rows_and_collects(self):
        self.fixture()
        with patch(PATCH,side_effect=deny()) as http:
            self.assertEqual(dev12.run(self.folder),2)
            self.assertEqual(http.call_count,1)
        self.assertEqual(self.status()["error_code"],"MODEL_PERMISSION_DENIED")
        with zipfile.ZipFile(next(self.root.glob("DEV12_RESULTS_dev12_*.zip"))) as z:
            rows=[json.loads(line) for line in z.read("run/evaluation.jsonl").splitlines()]
            self.assertEqual(len(rows),48)
            self.assertTrue(all(r["status"]=="not_run" and r["action_compliant"] is None for r in rows))
            self.assertIn("failure.txt",z.namelist())

    def test_drift_mid_run_keeps_completed_scores(self):
        self.fixture()
        count=0
        def drift(request,timeout):
            nonlocal count
            count+=1
            if count==18:
                return reply(response("{}",model="deepseek-v4-1-flash-261214"))
            return offline_http(request,timeout)
        with patch(PATCH,side_effect=drift) as http:
            self.assertEqual(dev12.run(self.folder),2)
            self.assertEqual(http.call_count,18)
        self.assertEqual(self.status()["error_code"],"MODEL_ID")
        rows=dev12.read_records(self.folder/"run/evaluation.jsonl")
        self.assertEqual([r["status"] for r in rows],["completed"]*4+["failed"]+["not_run"]*43)
        self.assertTrue(all(r["action_compliant"] is None for r in rows[4:]))

    def test_release_change_after_key_stops_preflight(self):
        gate=self.fixture()
        gate.side_effect=[gate.return_value,ValueError("Changed")]
        with patch(PATCH) as http:
            self.assertEqual(dev12.run(self.folder),2)
            http.assert_not_called()

    def test_existing_folder_not_reused(self):
        self.folder.mkdir()
        with patch(PATCH) as http,self.assertRaises(FileExistsError):
            dev12.run(self.folder)
        http.assert_not_called()
