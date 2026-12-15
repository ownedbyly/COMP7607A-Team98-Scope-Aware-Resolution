"""Offline regression tests for the R4.3 Held-out release boundary."""
import json
import unittest
from unittest.mock import patch

import r4_core as core
from src.aihubmix_client import AIHubMixClient
from src.compactor import SUMMARY_SCHEMA
from src.ollama_client import ModelError, fingerprint
from src.phase1 import RESPONSE_MODEL


class MemoryStore:
    def __init__(self):
        self.rows = []
    def write(self, row):
        self.rows.append(row)


class FakeClient:
    def __init__(self, config, record_call, failures):
        self.record_call = record_call
        self.failures = list(failures)
        self.calls = []
        self.last_error_code = None
    def chat(self, messages, schema, stage, episode_id=None, condition=None, num_predict=None):
        self.calls.append(num_predict)
        if self.failures:
            code = self.failures.pop(0)
            if code:
                self.last_error_code = code
                self.record_call({"record_type":"model_call", "stage":stage,
                                  "episode_id":episode_id, "condition":condition,
                                  "attempted":True, "status":"failed", "error_code":code})
                raise ModelError(code)
        self.last_error_code = None
        self.record_call({"record_type":"model_call", "stage":stage,
                          "episode_id":episode_id, "condition":condition,
                          "attempted":True, "status":"completed"})
        return '{"summary":"offline summary"}'


def model_record(payload, schema, episode, condition, finish, status, error=None):
    content = '{"summary":"partial"}' if finish == 'length' else '{"summary":"complete"}'
    usage = {"prompt_tokens":11,"completion_tokens":19,"total_tokens":30}
    response = {"id":"fixture","model":RESPONSE_MODEL,
                "choices":[{"finish_reason":finish,
                            "message":{"role":"assistant","content":content}}],
                "usage":usage}
    row = {"record_type":"model_call","stage":"compaction","episode_id":episode,
           "condition":condition,"provider":"aihubmix","origin":"live",
           "request":payload,"request_sha256":fingerprint(payload),
           "schema_sha256":fingerprint(schema),"response":response,
           "actual_model":RESPONSE_MODEL,"usage":usage,
           "prompt_tokens":11,"completion_tokens":19,"total_tokens":30,
           "http_status":200,"status":status,"attempted":True,
           "finish_reason":finish}
    if error:
        row['error_code'] = error
    else:
        row['schema_valid'] = True
    return row


class R43Tests(unittest.TestCase):
    def setUp(self):
        self.cfg = {
            "provider":"aihubmix", "model":"deepseek-v4.1-flash-1017",
            "base_url":"https://aihubmix.com/v1", "api_key_env":"AIHUBMIX_API_KEY",
            "timeout_seconds":180, "options":{"temperature":0,"max_tokens":768},
            "response_mode":"json_object", "disable_thinking":True,
            "expected_response_model":RESPONSE_MODEL, "require_model_echo":True,
            "summary_num_predict":512, "extraction_num_predict":1800,
            "preflight_max_tokens":128
        }

    def test_heldout_boundary_rescues_only_length_once(self):
        store = MemoryStore()
        with patch.object(core, 'AIHubMixClient',
                          side_effect=lambda cfg, cb: FakeClient(cfg, cb, ['TRUNCATED', None])) as factory:
            boundary = core.Boundary(self.cfg, store, 'heldout')
            result = boundary.chat([{"role":"system","content":"Summarize"}],
                                   SUMMARY_SCHEMA, 'compaction', 'HLD-001', 'C2', 512)
        self.assertEqual(result, '{"summary":"offline summary"}')
        self.assertEqual(factory.call_count, 1)
        self.assertEqual(boundary.client.calls, [512, 768])
        self.assertEqual(boundary.n, 2)
        self.assertEqual([r['status'] for r in store.rows], ['failed','completed'])

    def test_heldout_boundary_does_not_rescue_transport_error(self):
        store = MemoryStore()
        with patch.object(core, 'AIHubMixClient',
                          side_effect=lambda cfg, cb: FakeClient(cfg, cb, ['CONNECT'])):
            boundary = core.Boundary(self.cfg, store, 'heldout')
            with self.assertRaises(ModelError):
                boundary.chat([{"role":"system","content":"Summarize"}],
                              SUMMARY_SCHEMA, 'compaction', 'HLD-001', 'C2', 512)
        self.assertEqual(boundary.client.calls, [512])
        self.assertEqual(boundary.n, 1)

    def test_replay_validates_length_then_exactly_one_768_rescue(self):
        codec = AIHubMixClient(self.cfg)
        messages = [{"role":"system","content":"Summarize"},
                    {"role":"user","content":"history"}]
        first = codec._payload(messages, SUMMARY_SCHEMA, 'compaction', 512)
        second = codec._payload(messages, SUMMARY_SCHEMA, 'compaction', 768)
        records = [model_record(first, SUMMARY_SCHEMA, 'HLD-001', 'C2',
                                'length', 'failed', 'TRUNCATED'),
                   model_record(second, SUMMARY_SCHEMA, 'HLD-001', 'C2',
                                'stop', 'completed')]
        replay = core.Replay(self.cfg, records, 'heldout')
        answer = replay.chat(messages, SUMMARY_SCHEMA, 'compaction', 'HLD-001', 'C2', 512)
        self.assertEqual(json.loads(answer), {"summary":"complete"})
        self.assertIsNone(next(replay.stream, None))

    def test_replay_rejects_non_length_retry_trigger(self):
        codec = AIHubMixClient(self.cfg)
        messages = [{"role":"system","content":"Summarize"},
                    {"role":"user","content":"history"}]
        first = codec._payload(messages, SUMMARY_SCHEMA, 'compaction', 512)
        records = [model_record(first, SUMMARY_SCHEMA, 'HLD-001', 'C2',
                                'length', 'failed', 'CONNECT')]
        replay = core.Replay(self.cfg, records, 'heldout')
        with self.assertRaises((ValueError, KeyError, ModelError)):
            replay.chat(messages, SUMMARY_SCHEMA, 'compaction', 'HLD-001', 'C2', 512)


if __name__ == '__main__':
    unittest.main()
