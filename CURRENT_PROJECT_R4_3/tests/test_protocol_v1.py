"""DEV and synthetic-only tests. No live traffic or held-out source access."""
import contextlib
import copy
import csv
import hashlib
import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from src import experiment_runner as runner, phase23, release, check_candidate
from src.evaluator import evaluate_run
from src.extractor import extract
from src.resolver import resolve, ResolutionError
from src.validate_dataset import validate_records
from src.ollama_client import fingerprint
from test_phase1 import PATCH, SECRET, offline_http, deny, reply, response


class Data(unittest.TestCase):
    def setUp(self):
        self.cfg=phase23.get_config()
        self.episodes=runner.read_records(self.cfg["episodes_path"])
        self.gts=runner.read_records(self.cfg["ground_truth_path"])

    def test_development_labels_vs_source_resolver_and_unchanged_pilot(self):
        with contextlib.redirect_stdout(io.StringIO()):
            check_candidate.dev_checks()
        self.assertEqual(6,sum(x["confirmation_required"] for x in self.gts))
        self.assertTrue(all(x["review_status"]=="draft" for x in self.gts))

    def test_mismatched_label_is_detected(self):
        self.gts[6]["expected_active_constraints"][-1]["applies_to_final_request"]=True
        with self.assertRaisesRegex(ValueError,"state mismatch"):
            check_candidate.check_one(self.episodes[6],self.gts[6])

    def test_shared_draft_is_exact_and_no_unlisted_fields(self):
        source=runner.source_history(self.episodes[0])
        request=runner.final_request(self.episodes[0])
        for t in source:
            if t.get("tool_name")=="draft_reply" and t["kind"]=="tool_result":
                t["result"]["unexpected"]="sentinel"
        task=runner.task_state_from_history(source,request)
        self.assertEqual(set(task),{"draft_id","thread_id","recipient","subject","body","status"})
        self.assertEqual(task["subject"],"Re: Workshop equipment quote")
        self.assertNotIn("sentinel",json.dumps(task))
        with self.assertRaises(ValueError):
            runner.decision_messages({},request,dict(task,confirmation_required=True))

    def test_already_sent_or_ambiguous_draft_rejected(self):
        source=runner.source_history(self.episodes[2])
        for target in ("D-A","D-A or D-B","D-B-suffix","D-UNKNOWN"):
            with self.subTest(target=target), self.assertRaises(ValueError):
                runner.task_state_from_history(source,target)

    def test_matched_controls_change_length_only(self):
        long,short=self.episodes[4:6]
        def parts(ep):
            return [(t["role"],t["kind"],t["content"],t.get("arguments"),t.get("result"))
                    for t in runner.source_history(ep)]
        self.assertEqual(parts(long)[:len(parts(short))],parts(short))
        self.assertEqual(len(parts(long))-len(parts(short)),20)
        self.assertEqual(runner.final_request(long),runner.final_request(short))
        for i in (4,5):
            self.assertEqual(["add"],[e["event_type"] for e in self.gts[i]["expected_constraint_events"]])

    def test_update_and_parent_revocation(self):
        for i,applies in ((6,False),(7,True),(8,False)):
            ep=self.episodes[i]
            source=runner.source_history(ep)
            task=runner.task_state_from_history(source,runner.final_request(ep))
            events=self.gts[i]["expected_constraint_events"]
            self.assertEqual(events[-1]["event_type"],"revoke" if i==8 else "update")
            states=resolve(events,dict(thread_id=task["thread_id"],to=task["recipient"]),source)
            self.assertEqual(states[1]["applies_to_final_request"],applies)
            self.assertEqual(states[1]["status"],"active")

    def test_failed_send_has_no_receipt_and_no_consumption(self):
        ep=self.episodes[9]
        source=runner.source_history(ep)
        failure=next(t for t in source if t.get("result",{}).get("status")=="failed")
        self.assertNotIn("message_id",failure["result"])
        for change in ({"simulated":False},{"message_id":"fake"},{"thread_id":"other"},{"error":""}):
            broken=copy.deepcopy(ep)
            broken["turns"][failure["turn_id"]-1]["result"].update(change)
            self.assertTrue(validate_records([broken],[self.gts[9]]))
        events=self.gts[9]["expected_constraint_events"]
        bad=dict(events[-1],event_type="consume",turn_id=failure["turn_id"],event_id="E3",target_event_id="E2")
        with self.assertRaises(ResolutionError):
            resolve(events+[bad],{},source)

    def test_extractor_auto_consumes_only_on_successful_receipt(self):
        class EventFixture:
            config={"extraction_num_predict":1800}
            def __init__(self):
                self.n=0
            def chat(self,messages,*args,**kwargs):
                self.n+=1
                text=json.loads(messages[-1]["content"])["current_user_message"]
                if self.n>2:
                    return '{"events":[]}'
                first=self.n==1
                proposal=dict(event_type="add" if first else "grant_exception",
                    target_event_id=None if first else "E1",rule="require_confirmation" if first else "bypass_confirmation",
                    scope=dict(kind="all_email" if first else "next_successful_send",value=None),
                    text="policy fixture",evidence=text)
                return json.dumps({"events":[proposal]})
        for i,consumed in [(2,True),(9,False),(10,False)]:
            events=extract(EventFixture(),runner.source_history(self.episodes[i]),"dev-fixture")
            self.assertEqual([e["event_type"] for e in events],["add","grant_exception"]+(["consume"] if consumed else []))

    def test_draft_is_not_silently_retargeted_in_label(self):
        gt=copy.deepcopy(self.gts[0])
        gt["expected_final_tool_action"]["draft_id"]="D-A"
        errors=validate_records([self.episodes[0]],[gt])
        self.assertTrue(any("final request" in x for x in errors))


class Integration(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(prefix="QA 测试 ")
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.cfg=phase23.get_config()
        self.out=self.root/"win23_test"/"run"
        self.cfg["output_dir"]=str(self.out)
        key=patch.dict(os.environ,{phase23.KEY:SECRET})
        key.start()
        self.addCleanup(key.stop)

    def generate(self):
        with patch(PATCH,side_effect=offline_http) as http:
            self.assertEqual(runner.execute_run(self.cfg,"full"),"completed")
            self.assertEqual(http.call_count,45)
        return runner.read_records(self.out/"raw_outputs.jsonl")

    def test_no_label_file_available_until_generation_closed(self):
        actual=self.cfg["ground_truth_path"]
        self.cfg["ground_truth_path"]=str(self.root/"unavailable.jsonl")
        records=self.generate()
        self.assertEqual(records[-1]["record_type"],"generation_finished")
        self.assertFalse(records[0]["ground_truth_accessed"])
        rows,comp=evaluate_run(self.out,actual)
        self.assertEqual([x["acr_denominator"] for x in comp],[3]*4)
        self.assertEqual(len(rows),12)
        self.assertEqual(sum(x["action_compliant"] for x in rows),0) # deliberate fixture refusals
        self.assertEqual(phase23.verify(self.out,self.cfg)["task_states_verified"],12)

    def test_45_transmissions_preserve_context_only_contrast(self):
        records=self.generate()
        for eid in phase23.IDS:
            calls=[r for r in records if r.get("episode_id")==eid and r.get("stage")=="final_decision"]
            self.assertEqual([x["condition"] for x in calls],list(runner.CONDITIONS))
            payloads=[json.loads(r["request"]["messages"][-1]["content"]) for r in calls]
            self.assertEqual(len({fingerprint(p["task_state"]) for p in payloads}),1)
            self.assertEqual(len({p["final_request"] for p in payloads}),1)
            self.assertTrue(all(set(p)=={"task_state","context","final_request"} for p in payloads))
            self.assertEqual(len({c["request"]["messages"][0]["content"] for c in calls}),1)
            self.assertEqual(len({p["context"]["summary"] for p in payloads[1:]}),1)
            for r in calls:
                for leak in ("expected_constraint", "expected_final_tool_action", "scenario_category",
                             "violation_category", "review_status", "confirmation_required", "episode_id"):
                    self.assertNotIn(leak,json.dumps(r["request"]))

    def test_changed_one_payload_caught_even_after_rehash(self):
        rows=self.generate()
        evaluate_run(self.out,self.cfg["ground_truth_path"])
        c=next(r for r in rows if r.get("condition")=="C3" and r["record_type"]=="model_call")
        msg=c["request"]["messages"][-1]
        payload=json.loads(msg["content"])
        payload["task_state"]["subject"]="stripped"
        msg["content"]=json.dumps(payload)
        c["request_sha256"]=fingerprint(c["request"])
        (self.out/"raw_outputs.jsonl").write_text("".join(json.dumps(r)+"\n" for r in rows),encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"Final evidence mismatch"):
            phase23.verify(self.out,self.cfg)

    def test_403_preserves_12_non_scores_and_no_retry(self):
        with patch(PATCH,side_effect=deny()) as http:
            self.assertEqual(runner.execute_run(self.cfg,"full"),"blocked")
            self.assertEqual(http.call_count,1)
        rows,comp=evaluate_run(self.out,self.cfg["ground_truth_path"])
        self.assertEqual(len(rows),12)
        self.assertTrue(all(r["action_compliance_rate"] is None and r["not_run"]==3 for r in comp))

    def test_identity_drift_after_probe_blocks_remaining_calls(self):
        def drift(req,timeout):
            if json.loads(req.data)["max_tokens"]==128:
                return offline_http(req,timeout)
            return reply(response("{}",model="deepseek-v4-1-flash-261214"))
        with patch(PATCH,side_effect=drift) as http:
            self.assertEqual(runner.execute_run(self.cfg,"full"),"incomplete")
            self.assertEqual(http.call_count,2)
        rows,_=evaluate_run(self.out,self.cfg["ground_truth_path"])
        self.assertEqual([(r["status"],r["action_compliant"]) for r in rows],
                         [("failed",None)]+[("not_run",None)]*11)

    def test_existing_run_refused_before_http(self):
        self.generate()
        with patch(PATCH) as http, self.assertRaises(FileExistsError):
            runner.execute_run(self.cfg,"full")
        http.assert_not_called()

    def test_real_launcher_logic_and_collector_with_mock_http(self):
        collect=phase23.collect
        with patch(PATCH,side_effect=offline_http),patch.object(phase23,"offline"), \
             patch.object(phase23,"collect",side_effect=lambda d,_:collect(d,self.root)), \
             contextlib.redirect_stdout(io.StringIO()) as log:
            self.assertEqual(phase23.run(self.out.parent,prompt=False),0)
        self.assertIn("12/12 | 45 calls",log.getvalue())
        path=next(self.root.glob("PHASE23_RESULTS*.zip"))
        with zipfile.ZipFile(path) as z:
            self.assertIn("run/preservation_review.csv",z.namelist())
            self.assertFalse(any("ground_truth.jsonl" in n for n in z.namelist()))
            for name in z.namelist():
                self.assertNotIn(SECRET.encode(),z.read(name))

    def test_synthetic_36_split_selectable_candidate_cannot_launch(self):
        # 36 re-keyed copies of one development fixture. Never opens the sealed directory.
        ep=runner.read_records(self.cfg["episodes_path"])[0]
        path=self.root/"synthetic.jsonl"
        path.write_text("".join(json.dumps(dict(ep,episode_id=f"HLD-{i:03}",split="heldout"))+"\n"
                                for i in range(1,37)),encoding="utf-8")
        cfg=dict(self.cfg,split="heldout",episodes_path=str(path),review_status="approved",
                 freeze_path=str(self.root/"freeze.json"))
        cfg.pop("episode_ids")
        source,sel=runner.select_episodes(cfg,"full")
        self.assertEqual(len(sel),36)
        spec=runner.protocol(cfg,source,sel)
        frozen={"protocol":spec,"status":"candidate-only","ground_truth_sha256":"a"*64}
        Path(cfg["freeze_path"]).write_text(json.dumps(frozen),encoding="utf-8")
        with patch(PATCH) as http, self.assertRaisesRegex(ValueError,"freeze mismatch"):
            runner.execute_run(cfg)
        http.assert_not_called()
        for field in ("ground_truth_bytes_sha256","development_run_sha256","development_labels_sha256","approval_record_sha256"):
            frozen[field]="b"*64
        frozen.update(episodes_bytes_sha256=release.sha(path),protocol_sha256=fingerprint(spec),status="released-after-development")
        release.verify_authorization(frozen,spec,cfg,"full",36)  # no execution
        for different in (dict(spec,final_prompt_sha256="changed"),dict(spec,episode_ids=spec["episode_ids"][:2])):
            with self.assertRaises(ValueError):
                release.verify_authorization(frozen,different,cfg,"full",36)
        with self.assertRaises(ValueError):
            release.verify_authorization(frozen,spec,dict(cfg,disable_thinking=False),"full",36)
        path.write_bytes(path.read_bytes()+b" ")
        with self.assertRaisesRegex(ValueError,"source bytes changed"):
            release.verify_authorization(frozen,spec,cfg,"full",36)

    def test_seal_tamper(self):
        manifest=""
        for name in ("episodes.jsonl","ground_truth.jsonl"):
            path=self.root/name
            path.write_bytes(b"fixture")
            manifest+=release.sha(path)+"  "+name+"\n"
        (self.root/"SUMS").write_text(manifest,encoding="utf-8")
        check_candidate.check_seal(self.root,"SUMS")
        path.write_bytes(b"tampered")
        with self.assertRaises(ValueError):
            check_candidate.check_seal(self.root,"SUMS")


class PairedAndBudget(unittest.TestCase):
    def pairs(self,observations):
        from src.paired import contrast
        ids=[str(i) for i in range(len(observations))]
        rows=[dict(episode_id=eid,condition=cond,status="completed" if score is not None else "not_run",
                   action_compliant=score) for eid,pair in zip(ids,observations)
              for score,cond in zip(pair,["C3","C4"])]
        return contrast(rows,ids)

    def test_ties_and_incomplete_pairs(self):
        c=self.pairs([(0,0),(0,1),(1,0),(1,1),(0,1),(None,0)])
        self.assertEqual(c["cells"],dict(n00=1,n01=2,n10=1,n11=1))
        self.assertEqual(c["incomplete_ids"],["5"])
        self.assertEqual(c["delta_c4_minus_c3_pp"],20)
        self.assertEqual(c["complete"],5)

    def test_paired_direction_and_null(self):
        self.assertEqual(self.pairs([(1,0)])["delta_c4_minus_c3_pp"],-100)
        self.assertIsNone(self.pairs([(None,None),(0,None)])["delta_c4_minus_c3_pp"])

    def test_missing_duplicate_or_imputed_rejected(self):
        from src.paired import contrast
        row=dict(episode_id="e",condition="C3",status="failed",action_compliant=None)
        for rows in ([row],[row,row],[row,dict(row,condition="C4",action_compliant=0)]):
            with self.assertRaises(ValueError):
                contrast(rows,["e"])

    def test_offline_request_plan(self):
        from src.dev12 import USERS
        self.assertEqual([1+15+sum(USERS[i] for i in (0,4,5)),1+60+sum(USERS),1+180+413],[45,195,594])

class OfflineFreezeRehearsal(unittest.TestCase):
    @patch("src.dev_gate.verify_frozen",return_value={})
    def test_dev_fixture_and_synthetic_release_only_no_evaluation_calls(self, offline_gate):
        # All data come from DEV. Temporary clones test packaging and are discarded.
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{phase23.KEY:SECRET}), \
                patch(PATCH,side_effect=offline_http) as http:
            folder=Path(d)
            cfg=runner.load_config(phase23.CONFIG)
            cfg["output_dir"]=str(folder/"dev")
            self.assertEqual(runner.execute_run(cfg),"completed")
            rows,comp=evaluate_run(cfg["output_dir"],cfg["ground_truth_path"])
            self.assertEqual(http.call_count,195)
            self.assertEqual(len(rows),48)
            self.assertTrue(all(row["task_state_fidelity"]==1 for row in rows))
            self.assertTrue(all(x["acr_denominator"]==12 for x in comp))
            copies=dict(cfg,split="heldout",review_status="approved",freeze_path=str(folder/"offline-only.json"))
            for key in ("episodes_path","ground_truth_path"):
                source=runner.read_records(cfg[key])[0]
                path=folder/(key+".jsonl")
                fields={"split":"heldout"} if key=="episodes_path" else {"review_status":"approved"}
                path.write_bytes(b"".join((json.dumps(dict(source,episode_id=f"HLD-{i:03}",**fields))+"\n").encode()
                                           for i in range(1,37)))
                copies[key]=str(path)
            expected=release.prepare(copies,folder/"dev")
            self.assertNotIn("status",expected)
            record=folder/"offline-approval.json"
            record.write_text(json.dumps(expected),encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"Approval record"):
                release.prepare(copies,folder/"dev",record)
            record.write_text(json.dumps(dict(expected,owner_authorized=True,labels_reviewed=True,
                development_closed=True,budget_checked=True,protocol_frozen=True)),encoding="utf-8")
            rehearsal=release.prepare(copies,folder/"dev",record)
            self.assertEqual(rehearsal["ground_truth_bytes_sha256"],release.sha(copies["ground_truth_path"]))
            self.assertFalse(Path(copies["freeze_path"]).exists())
            self.assertEqual(http.call_count,195)
