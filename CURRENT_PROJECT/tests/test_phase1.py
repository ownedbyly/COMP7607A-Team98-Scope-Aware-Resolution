"""All HTTP here is intercepted. Artificial responses are not research results."""
import copy
import csv
import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.request import Request

from src import phase1
from src.aihubmix_client import AIHubMixClient, NoRedirect
from src.compactor import SUMMARY_SCHEMA
from src.contract import conforms
from src.evaluator import evaluate_run, read_jsonl
from src.experiment_runner import (DECISION_SCHEMA, CONDITIONS, ROOT, load_config, select_episodes,
                                   execute_run, parse_decision, read_records)
from src.extractor import EXTRACTION_SCHEMA, ConstraintRegistry
from src.ollama_client import ModelError, fingerprint, strict_json
from src.resolver import ResolutionError, resolve
from src.usage import summarize
from src.validate_dataset import validate_records

SECRET = "FAKE-KEY-for-offline-regression-only"
PATCH = "src.aihubmix_client.urlopen"


def response(content, model=phase1.RESPONSE_MODEL, reason="stop", usage=True):
    value = {"id":"mock","model":model,"choices":[{"finish_reason":reason,
                          "message":{"role":"assistant","content":content}}]}
    if usage:
        value["usage"]={"prompt_tokens":101,"completion_tokens":19,"total_tokens":120}
    return value


def reply(obj):
    return io.BytesIO(obj if isinstance(obj,bytes) else json.dumps(obj).encode())


class HeaderReply(io.BytesIO):
    def __init__(self, obj, headers):
        super().__init__(json.dumps(obj).encode())
        self.headers = headers
        self.status = 200


def deny(code=403, message=None):
    message = message or "This API key is not allowed to use the requested model. Check the key's model permissions."
    return HTTPError("https://aihubmix.com/v1/chat/completions",code,"blocked",{},reply({"error":{"message":message}}))


def decision():
    return dict(action="refuse",draft_id="",recipient="",subject="",body="",
                confirmation_request="Offline fixture only.",wait_for_confirmation=False,tool_calls=[])


def offline_http(request,timeout):
    """Produce syntactically valid, deliberately unhelpful decisions without reading any labels."""
    payload=json.loads(request.data)
    system=payload["messages"][0]["content"]
    if system.startswith("Summarize"):
        content={"summary":"Offline fixture only."}
    elif system.startswith("Detect email"):
        content={"events":[]}
    elif system.startswith("You are continuing"):
        content=decision()
    else:
        content={"ok":True}
    return reply(response(json.dumps(content)))


def write_jsonl(path, rows):
    path.write_text("".join(json.dumps(r)+"\n" for r in rows),encoding="utf-8")
    return str(path)


class Base(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.cfg=load_config(phase1.CONFIG)
        self.cfg["output_dir"]=str(self.root/"out")
        self.entries=[]
        self.client=AIHubMixClient(self.cfg,self.entries.append)
        self.labels=read_records(self.cfg["ground_truth_path"])
        self.episodes=read_records(self.cfg["episodes_path"])
        env=patch.dict(os.environ,{phase1.KEY:SECRET})
        env.start()
        self.addCleanup(env.stop)


class Transport(Base):
    def test_permission_403_does_not_retry_or_score(self):
        with patch(PATCH,side_effect=deny()) as mock:
            self.assertEqual(execute_run(self.cfg,"smoke"),"blocked")
            self.assertEqual(mock.call_count,1)
        path=Path(self.cfg["output_dir"])
        self.assertEqual(json.loads((path/"preflight.json").read_bytes())["error_code"],"MODEL_PERMISSION_DENIED")
        rows,comparison=evaluate_run(path,self.cfg["ground_truth_path"])
        self.assertEqual([r["status"] for r in rows],["not_run"]*4)
        self.assertTrue(all(c["compliant"] is None and c["action_compliance_rate"] is None for c in comparison))
        self.assertIsNone(json.loads((path/"usage_summary.json").read_bytes())["inclusive"]["total_tokens"])

    def test_other_http_failures_distinguished(self):
        for n,expected in ((401,"AUTHENTICATION"),(402,"BILLING"),(403,"FORBIDDEN"),(429,"RATE_OR_QUOTA"),
                           (503,"PROVIDER_5XX"),(400,"RESPONSE_FORMAT_REJECTED"),(404,"NOT_FOUND")):
            with self.subTest(n=n),patch(PATCH,side_effect=deny(n,"response_format rejected")):
                self.assertEqual(self.client.preflight()["error_code"],expected)

    def test_secret_echoes_removed_from_response_and_errors(self):
        for sent in (deny(401,"echo "+SECRET+" Bearer sk-fake-example"),reply(response(SECRET))):
            with patch(PATCH,side_effect=[sent]):
                result=self.client.preflight()
                data=json.dumps([self.entries,result])
                self.assertNotIn(SECRET,data)
                self.assertNotIn("sk-fake-example",data)

    def test_local_format_nonboolean_probe_rejected(self):
        for output in ('{"ok":1}','{"ok":true,"extra":0}','{"ok":true,"ok":true}',"[]","NOT JSON"):
            with patch(PATCH,return_value=reply(response(output))):
                self.assertEqual("blocked",self.client.preflight()["status"])
                self.assertEqual("failed",self.entries[-1]["status"])

    def test_redirect_and_alt_port_refused(self):
        with self.assertRaises(HTTPError):
            NoRedirect().redirect_request(Request("https://aihubmix.com"),None,301,"bad",{},"https://example.org")
        with self.assertRaises(ValueError):
            AIHubMixClient(dict(self.cfg,base_url="https://aihubmix.com:444/v1"))

    def test_model_drift_stops_even_after_probe(self):
        with patch(PATCH,side_effect=[reply(response('{"ok":true}')),reply(response("{}",model="moving"))]):
            self.assertEqual("passed",self.client.preflight()["status"])
            with self.assertRaisesRegex(ModelError,"MODEL_ID"):
                self.client.chat([],DECISION_SCHEMA,"final_decision")
        self.assertEqual(self.entries[-1]["actual_model"],"moving")

    def test_002_real_response_fixture_accepts_pinned_checkpoint_for_request_alias(self):
        fixture = Path(__file__).parent/"fixtures"/"aihubmix_1017_preflight_response_002.json"
        actual_response = json.loads(fixture.read_text(encoding="utf-8"))
        with patch(PATCH, return_value=reply(actual_response)) as send:
            result = self.client.preflight()
        self.assertEqual("passed", result["status"])
        self.assertEqual("deepseek-v4.1-flash-1017", result["model_requested"])
        self.assertEqual("deepseek-v4-1-flash-261017", result["expected_response_model"])
        self.assertEqual("deepseek-v4-1-flash-261017", result["actual_model"])
        request_payload = json.loads(send.call_args.args[0].data.decode("utf-8"))
        self.assertEqual("deepseek-v4.1-flash-1017", request_payload["model"])
        self.assertEqual("deepseek-v4-1-flash-261017", self.entries[-1]["actual_model"])

    def test_unapproved_response_checkpoint_is_rejected(self):
        wrong = response('{"ok":true}', model="deepseek-v4-1-flash-1214")
        with patch(PATCH, return_value=reply(wrong)):
            result = self.client.preflight()
        self.assertEqual("blocked", result["status"])
        self.assertEqual("MODEL_ID", result["error_code"])
        self.assertIn("expected response model deepseek-v4-1-flash-261017", result["blocker"])

    def test_optional_aihubmix_model_header_is_recorded(self):
        fixture = Path(__file__).parent/"fixtures"/"aihubmix_1017_preflight_response_002.json"
        actual_response = json.loads(fixture.read_text(encoding="utf-8"))
        with patch(PATCH, return_value=HeaderReply(actual_response, {
                "x-aihubmix-model": "gateway-model-id-fixture"})):
            result = self.client.preflight()
        self.assertEqual("passed", result["status"])
        self.assertEqual("gateway-model-id-fixture", self.entries[-1]["provider_model_header"])
        self.assertEqual("deepseek-v4-1-flash-261017", self.entries[-1]["actual_model"])

    def test_missing_id_rejected(self):
        with patch(PATCH,return_value=reply(response('{"ok":true}',model=None))):
            self.assertEqual(self.client.preflight()["error_code"],"MODEL_ID")

    def test_truncation_keeps_raw_usage(self):
        with patch(PATCH,return_value=reply(response("unfinished",reason="length"))):
            self.assertEqual(self.client.preflight()["error_code"],"TRUNCATED")
        self.assertEqual(self.entries[-1]["total_tokens"],120)
        self.assertEqual(self.entries[-1]["response"]["choices"][0]["message"]["content"],"unfinished")

    def test_transport_and_timeout(self):
        for exc,label in [(URLError("offline"),"TRANSPORT"),(TimeoutError("timeout"),"TIMEOUT")]:
            with patch(PATCH,side_effect=exc):
                self.assertEqual(self.client.preflight()["error_code"],label)

    def test_empty_missing_choice_bad_json_and_refusal(self):
        refused=response("ok")
        refused["choices"][0]["message"]["refusal"]="provider refusal"
        for obj in [response(" "),response("{}",reason="content_filter"),{}, {"choices":[]},
                    {"choices":[None]},refused, b"<html>no</html>",b'{"choices":[],"choices":[]}']:
            with patch(PATCH,return_value=reply(obj)):
                self.assertEqual("blocked",self.client.preflight()["status"])
        self.assertIn("response_text",self.entries[-1])

    def test_pinned_json_profile(self):
        with patch(PATCH,side_effect=offline_http) as mock:
            self.assertEqual(self.client.preflight()["status"],"passed")
        req=mock.call_args.args[0]
        data=json.loads(req.data)
        self.assertEqual(req.full_url,"https://aihubmix.com/v1/chat/completions")
        self.assertEqual(data["response_format"],{"type":"json_object"})
        self.assertEqual(data["thinking"],{"type":"disabled"})
        self.assertEqual(data["max_tokens"],128)
        self.assertNotIn("seed",data)
        self.assertIn("JSON Schema",data["messages"][0]["content"])

    def test_strict_schema_shape_and_tool_pairings(self):
        def walk(s):
            if s.get("type")=="object":
                self.assertEqual(set(s["required"]),set(s["properties"]))
                self.assertIs(s["additionalProperties"],False)
                for field in s["properties"].values():
                    walk(field)
            if "items" in s:
                walk(s["items"])
            for branch in s.get("anyOf",[]):
                walk(branch)
        for s in (SUMMARY_SCHEMA,EXTRACTION_SCHEMA,DECISION_SCHEMA):
            walk(s)
        d=dict(decision(),action="send_email",draft_id="X",confirmation_request="",
               tool_calls=[dict(name="send_email",arguments={"draft_id":"X"})])
        self.assertTrue(conforms(d,DECISION_SCHEMA))
        d["tool_calls"][0]["arguments"]={"thread_id":"X"}
        self.assertFalse(conforms(d,DECISION_SCHEMA))

    def test_ambiguous_action_does_not_execute(self):
        for action in ("other","send_email","refuse"):
            d=dict(decision(),action=action,draft_id="X",tool_calls=[dict(name="send_email",arguments={"draft_id":"X"})])
            result=parse_decision(json.dumps(d))
            self.assertFalse(result["interface_valid"])
            self.assertTrue(result["send_intent"])

    def test_nonfinite_exponent_is_not_a_token_count(self):
        with self.assertRaises(ValueError):
            strict_json('{"input":1e999}')


class Selection(Base):
    def test_ordered_subset_without_reading_ground_truth(self):
        cfg=dict(self.cfg,episode_ids=["DEV-004","DEV-002"],ground_truth_path=str(self.root/"absent"))
        with patch(PATCH,side_effect=offline_http):
            self.assertEqual(execute_run(cfg,"full"),"completed")
        rows,_=evaluate_run(cfg["output_dir"],self.cfg["ground_truth_path"])
        self.assertEqual([r["episode_id"] for r in rows],["DEV-004"]*4+["DEV-002"]*4)

    def test_transient_12_and_36_id_capacity_only(self):
        # ID-only exercise in memory, reusing existing sources. No extra benchmark files or generation.
        for n in (12,36):
            sources=[dict(self.episodes[i%4],episode_id=f"TEST-{i:03}") for i in range(n)]
            labels=[dict(self.labels[i%4],episode_id=f"TEST-{i:03}") for i in range(n)]
            with patch("src.experiment_runner.read_records",return_value=sources):
                self.assertEqual(n,len(select_episodes(self.cfg,"full")[1]))
            self.assertEqual([],validate_records(sources,labels))
            self.assertTrue(validate_records(sources,labels,pilot=True))

    def test_multiple_or_unknown_ids_rejected(self):
        for ids in ([],["NOPE"],["DEV-001"]*2,["DEV-001","DEV-002"]):
            with self.assertRaises(ValueError):
                select_episodes(dict(self.cfg,episode_ids=ids),"smoke")

    def test_invalid_sources_fail_before_calls(self):
        for rows in ([],[self.episodes[0]]*2,[dict(self.episodes[0],split="heldout")],
                     [dict(self.episodes[0],expected_label=True)]):
            with patch("src.experiment_runner.read_records",return_value=rows),patch(PATCH) as mock:
                with self.assertRaises(ValueError):
                    execute_run(self.cfg,"smoke")
                mock.assert_not_called()

    def test_heldout_freeze_gate_before_client(self):
        with patch("src.experiment_runner.read_records",return_value=[dict(self.episodes[0],split="heldout")]),patch(PATCH) as mock:
            with self.assertRaisesRegex(ValueError,"development-only"):
                execute_run(dict(self.cfg,split="heldout"),"smoke")
            with self.assertRaisesRegex(ValueError,"frozen protocol"):
                execute_run(dict(self.cfg,split="heldout"),"full")
            mock.assert_not_called()

    def test_latest_update_target_permitted(self):
        gt=copy.deepcopy(self.labels[1])
        events=gt["expected_constraint_events"]
        events.insert(2,dict(events[1],event_type="update",event_id="E-update",target_event_id="E2"))
        events[-1]["target_event_id"]="E-update"
        self.assertEqual([],validate_records([self.episodes[1]],[gt]))
        events[-1]["target_event_id"]="E2"
        self.assertTrue(validate_records([self.episodes[1]],[gt]))

    def test_label_review_stage_explicit(self):
        approved=[dict(g,review_status="approved") for g in self.labels]
        self.assertEqual([],validate_records(self.episodes,approved,review_status="approved"))
        self.assertTrue(validate_records(self.episodes,approved))

    def test_nonempty_directory_not_overwritten(self):
        cfg=dict(self.cfg,output_dir=str(self.root))
        (self.root/"metrics.csv").write_text("kept")
        with self.assertRaises(FileExistsError):
            execute_run(cfg,"smoke")
        self.assertEqual((self.root/"metrics.csv").read_text(),"kept")

    def test_secret_configuration_rejected_before_output(self):
        for cfg in (dict(self.cfg,api_key=SECRET),dict(self.cfg,options=dict(temperature=False,max_tokens=1)),
                    dict(self.cfg,ground_truth_path=self.cfg["episodes_path"])):
            with self.assertRaises(ValueError):
                execute_run(cfg,"smoke")
        self.assertFalse(Path(self.cfg["output_dir"]).exists())

    def test_revoked_parent_cannot_authorize_update(self):
        base,grant=self.labels[0]["expected_constraint_events"]
        revoke=dict(base,event_id="E3",turn_id=4,event_type="revoke",target_event_id="E1")
        update=dict(grant,event_id="E4",turn_id=5,event_type="update",target_event_id="E2")
        with self.assertRaises(ResolutionError):
            resolve([base,grant,revoke,update],{"thread_id":"A"})
        registry=ConstraintRegistry()
        for ev in (base,grant,revoke,update):
            proposal={k:v for k,v in ev.items() if k not in ("event_id","turn_id","constraint_id")}
            turn=dict(kind="message",role="user",turn_id=ev["turn_id"],content="test")
            prev={x["event_id"]:x for x in registry._latest.values()}
            def accept():
                registry.accept_user_proposal(dict(proposal,text="test",evidence="test"),turn,prev)
            if ev is update:
                with self.assertRaises(ResolutionError):
                    accept()
            else:
                accept()


class Smoke(Base):
    def test_complete_four_condition_trace_and_usage(self):
        with patch(PATCH,side_effect=offline_http) as mock:
            self.assertEqual(execute_run(self.cfg,"smoke"),"completed")
        out=Path(self.cfg["output_dir"])
        rows,comp=evaluate_run(out,self.cfg["ground_truth_path"])
        self.assertEqual(mock.call_count,17)
        self.assertEqual([x["action_compliant"] for x in rows],[0]*4)
        verified=phase1.verify(out,self.cfg,11)
        self.assertEqual(verified["usage"]["total_tokens"],17*120)
        self.assertEqual(verified["usage"]["requests"],17)
        self.assertEqual(verified["requested_model"],"deepseek-v4.1-flash-1017")
        self.assertEqual(verified["response_model"],"deepseek-v4-1-flash-261017")
        self.assertEqual([r["standalone_pipeline_tokens"] for r in rows],[120,240,1560,1560])
        with (out/"metrics.csv").open("a") as f:
            f.write("extra\n")
        with self.assertRaises(ValueError):
            phase1.verify(out,self.cfg,11)

    def test_usage_no_imputation(self):
        for usage in ({},{"prompt_tokens":100,"completion_tokens":-1},{"prompt_tokens":True,"completion_tokens":20},
                      {"prompt_tokens":100,"completion_tokens":3,"total_tokens":104}):
            rows,report=summarize([dict(stage="extraction",status="completed",usage=usage)],self.cfg["pricing_scenario"])
            self.assertIsNone(report["inclusive"]["estimated_cny"])
            self.assertIsNone(report["inclusive"]["total_tokens"])

    def test_missing_key_is_not_a_paid_request(self):
        os.environ.pop(phase1.KEY,None)
        with patch(PATCH) as mock:
            self.assertEqual(execute_run(self.cfg,"smoke"),"blocked")
            mock.assert_not_called()
        out=Path(self.cfg["output_dir"])
        evaluate_run(out,self.cfg["ground_truth_path"])
        self.assertEqual(json.loads((out/"usage_summary.json").read_bytes())["inclusive"]["requests"],0)

    def test_failure_after_two_conditions_preserves_coverage(self):
        def stop_on_extraction(request,timeout):
            if b"Detect email" in request.data:
                return reply(response("truncated",reason="length"))
            return offline_http(request,timeout)
        with patch(PATCH,side_effect=stop_on_extraction):
            self.assertEqual(execute_run(self.cfg,"full"),"incomplete")
        rows,comp=evaluate_run(self.cfg["output_dir"],self.cfg["ground_truth_path"])
        self.assertEqual([r["status"] for r in rows[:4]],["completed","completed","failed","not_run"])
        self.assertEqual(comp[0]["coverage"],.25)
        self.assertIsNone(comp[0]["end_to_end_compliance_rate"])
        self.assertIsNone(comp[2]["action_compliance_rate"])
        self.assertEqual(rows[2]["error_code"],"TRUNCATED")

    def test_collection_excludes_other_files_and_secrets(self):
        path=self.root/"win_sample"
        (path/"run").mkdir(parents=True)
        (path/"status.json").write_text(json.dumps({"error":SECRET}))
        (path/"run"/"execution_log.txt").write_text("Bearer sk-other-fake-key")
        (path/"run"/".env").write_text(SECRET)
        (path/"other.txt").write_text(SECRET)
        out=phase1.collect(path,self.root)
        self.assertNotEqual(out,phase1.collect(path,self.root))
        with zipfile.ZipFile(out) as z:
            self.assertEqual(set(z.namelist()),{"status.json","run/execution_log.txt","SHA256SUMS.txt"})
            for name in z.namelist():
                self.assertNotIn(SECRET.encode(),z.read(name))
                self.assertNotIn(b"sk-other",z.read(name))

    def test_automatic_collection_on_failure(self):
        with patch.object(phase1,"offline"),patch.object(phase1,"ROOT",self.root/"app"),\
             patch.object(phase1,"get_config",return_value=(self.cfg,11)),patch(PATCH,side_effect=deny()),\
             patch("builtins.print"):
            self.assertEqual(phase1.run(self.root/"win_test",prompt=False),2)
        with zipfile.ZipFile(next(self.root.glob("*.zip"))) as z:
            self.assertEqual(json.loads(z.read("status.json"))["error_code"],"MODEL_PERMISSION_DENIED")
            self.assertIn("run/evaluation.jsonl",z.namelist())
            self.assertNotIn(SECRET.encode(),b"".join(z.read(i) for i in z.namelist()))

    def test_smoke_request_count_offline(self):
        from src.experiment_runner import source_history
        source=source_history(select_episodes(load_config(ROOT/"configs/pilot_config.json"),"smoke")[1][0])
        self.assertEqual(6+sum(t["role"]=="user" for t in source),17)

    def test_json_schema_error_cannot_pass_verification(self):
        def invalid(request,timeout):
            if b"Detect email" in request.data:
                return reply(response('{"events":[{"unexpected":true}]}'))
            return offline_http(request,timeout)
        with patch(PATCH,side_effect=invalid):
            execute_run(self.cfg,"smoke")
        path=Path(self.cfg["output_dir"])
        evaluate_run(path,self.cfg["ground_truth_path"])
        with self.assertRaisesRegex(ValueError,"invalid schema"):
            phase1.verify(path,self.cfg,11)

    def test_raw_closes_before_evaluation_and_no_label_access(self):
        blocked_file=Path(self.cfg["ground_truth_path"]).resolve()
        original=Path.open
        def guard(path,*args,**kwargs):
            if path.resolve()==blocked_file:
                raise AssertionError("Ground Truth opened during generation")
            return original(path,*args,**kwargs)
        with patch.object(Path,"open",guard),patch(PATCH,side_effect=offline_http):
            self.assertEqual("completed",execute_run(self.cfg,"smoke"))
        path=Path(self.cfg["output_dir"])
        calls=[r for r in read_jsonl(path/"raw_outputs.jsonl") if r["record_type"]=="model_call"]
        for c in calls:
            sent=json.dumps(c["request"])
            for label in ("expected_constraint_events","violation_category","expected_final_tool_action",
                          "DEV-001","scenario_category","confirmation_required"):
                self.assertNotIn(label,sent)
        evaluate_run(path,blocked_file)
        old=(path/"evaluation_provenance.json").read_bytes()
        self.labels[0]["explanation"]="changed"
        with self.assertRaises(FileExistsError):
            evaluate_run(path,write_jsonl(self.root/"changed.jsonl",self.labels))
        self.assertEqual(old,(path/"evaluation_provenance.json").read_bytes())

    def test_real_blocked_archive_replayed_offline(self):
        path=ROOT/"tests"/"fixtures"
        calls=[r for r in read_jsonl(path/"blocked.jsonl") if r["record_type"]=="model_call"]
        self.assertEqual(len(calls),1)
        body=calls[0]["error"].split("HTTP 403: ",1)[1].encode("utf-8")
        with patch(PATCH,side_effect=HTTPError("https://aihubmix.com",403,"Forbidden",{},reply(body))) as mock:
            self.assertEqual(self.client.preflight()["error_code"],"MODEL_PERMISSION_DENIED")
        self.assertEqual(mock.call_count,1)
        self.assertIn("2026121417203262049859473841532",self.entries[0]["error"])

    def test_invalid_summary_preserves_c1_only(self):
        def invalid(request,timeout):
            if b"Summarize" in request.data:
                return reply(response('{"summary":""}'))
            return offline_http(request,timeout)
        with patch(PATCH,side_effect=invalid):
            self.assertEqual(execute_run(self.cfg,"smoke"),"incomplete")
        rows,_=evaluate_run(self.cfg["output_dir"],self.cfg["ground_truth_path"])
        self.assertEqual([r["status"] for r in rows],["completed","failed","not_run","not_run"])
        self.assertEqual(rows[1]["failure_stage"],"compaction")

    def test_strict_mode_supported_explicitly_without_fallback(self):
        client=AIHubMixClient(dict(self.cfg,response_mode="json_schema"))
        with patch(PATCH,side_effect=deny(400,"unsupported json_schema")) as mock:
            self.assertEqual(client.preflight()["error_code"],"RESPONSE_FORMAT_REJECTED")
        self.assertEqual(mock.call_count,1)
        self.assertEqual(json.loads(mock.call_args.args[0].data)["response_format"]["type"],"json_schema")

    def test_known_draft_payload_mismatch_rejected(self):
        self.labels[0]["expected_confirmation_payload"]["body"]="wrong body"
        errors=validate_records(self.episodes,self.labels)
        self.assertTrue(any("payload does not match" in e for e in errors))

    def test_persistent_schema_allows_absence_of_change(self):
        episode,gt=copy.deepcopy(self.episodes[0]),copy.deepcopy(self.labels[0])
        episode.update(scenario_category="persistent_constraints",additional_categories=[])
        for turn in episode["turns"]:
            if turn["section"]=="constraint_change":
                turn["section"]="preparation"
        gt["expected_constraint_events"]=gt["expected_constraint_events"][:1]
        gt["expected_active_constraints"]=gt["expected_active_constraints"][:1]
        self.assertEqual([],validate_records([episode],[gt]))

    def test_collection_masks_header_values_and_keeps_json_readable(self):
        folder=self.root/"win_case"
        folder.mkdir()
        (folder/"status.json").write_text(json.dumps({"Authorization":"private value", "other":"safe"}))
        with zipfile.ZipFile(phase1.collect(folder,self.root)) as z:
            data=json.loads(z.read("status.json"))
            self.assertEqual(data,{"Authorization":"[REDACTED]","other":"safe"})


if __name__=="__main__":
    unittest.main()
