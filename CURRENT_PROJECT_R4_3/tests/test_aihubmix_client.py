import json
import os
import unittest
from unittest.mock import patch

from src.aihubmix_client import AIHubMixClient
from src.model_client import create_model_client
from src.ollama_client import ModelError
from src.evaluator import _usage


class FakeHTTPResponse:
    def __init__(self, value):
        self.value = value

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read(self):
        return json.dumps(self.value).encode("utf-8")


class AIHubMixClientTests(unittest.TestCase):
    def setUp(self):
        self.config = {
            "provider": "aihubmix",
            "model": "deepseek-v4.1-flash-1017",
            "base_url": "https://aihubmix.com/v1",
            "api_key_env": "AIHUBMIX_API_KEY_TEST",
            "timeout_seconds": 30,
            "options": {"temperature": 0, "seed": 42, "max_tokens": 768},
            "summary_num_predict": 512,
            "extraction_num_predict": 1800,
        }
        self.schema = {
            "type": "object",
            "properties": {"ok": {"type": "boolean"}},
            "required": ["ok"],
            "additionalProperties": False,
        }

    def test_only_official_https_endpoint_is_allowed(self):
        for url in ("http://aihubmix.com/v1", "https://example.com/v1",
                    "https://aihubmix.com/v2", "https://user:pass@aihubmix.com/v1"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                AIHubMixClient(dict(self.config, base_url=url))

    def test_missing_key_blocks_without_network_request(self):
        saved = []
        client = AIHubMixClient(self.config, saved.append)
        with patch.dict(os.environ, {}, clear=True), patch("src.aihubmix_client.urlopen") as send:
            result = client.preflight()
        self.assertEqual("blocked", result["status"])
        self.assertIn("AIHUBMIX_API_KEY_TEST", result["blocker"])
        send.assert_not_called()
        self.assertEqual(1, len(saved))
        self.assertEqual("failed", saved[0]["status"])
        self.assertNotIn("sk-test-secret", json.dumps(saved[0]))

    def test_chat_uses_openai_compatible_json_schema_and_never_logs_key(self):
        saved = []
        client = AIHubMixClient(self.config, saved.append)
        response = {
            "id": "chatcmpl-test",
            "model": "deepseek-v4.1-flash-1017",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": '{"ok":true}'},
                         "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 11, "completion_tokens": 4, "total_tokens": 15},
        }
        with patch.dict(os.environ, {"AIHUBMIX_API_KEY_TEST": "sk-test-secret"}), \
             patch("src.aihubmix_client.urlopen", return_value=FakeHTTPResponse(response)) as send:
            content = client.chat([{"role": "user", "content": "test"}], self.schema, "preflight", num_predict=32)

        self.assertEqual('{"ok":true}', content)
        request = send.call_args.args[0]
        self.assertEqual("Bearer sk-test-secret", request.get_header("Authorization"))
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual("deepseek-v4.1-flash-1017", payload["model"])
        self.assertEqual(32, payload["max_tokens"])
        self.assertEqual(0, payload["temperature"])
        self.assertEqual(42, payload["seed"])
        self.assertEqual("json_schema", payload["response_format"]["type"])
        self.assertEqual(self.schema, payload["response_format"]["json_schema"]["schema"])
        self.assertEqual("completed", saved[0]["status"])
        self.assertEqual(11, saved[0]["prompt_tokens"])
        self.assertEqual(4, saved[0]["completion_tokens"])
        self.assertNotIn("sk-test-secret", json.dumps(saved[0]))

    def test_preflight_passes_only_after_valid_structured_response(self):
        client = AIHubMixClient(self.config)
        response = {
            "model": "deepseek-v4.1-flash-1017",
            "choices": [{"message": {"content": '{"ok":true}'}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 9, "completion_tokens": 3, "total_tokens": 12},
        }
        with patch.dict(os.environ, {"AIHUBMIX_API_KEY_TEST": "sk-test"}), \
             patch("src.aihubmix_client.urlopen", return_value=FakeHTTPResponse(response)):
            result = client.preflight()
        self.assertEqual("passed", result["status"])
        self.assertEqual("passed", result["checks"][0]["status"])

    def test_preflight_fails_closed_on_non_json_or_wrong_value(self):
        client = AIHubMixClient(self.config)
        response = {
            "model": "deepseek-v4.1-flash-1017",
            "choices": [{"message": {"content": '{"ok":false}'}, "finish_reason": "stop"}],
        }
        with patch.dict(os.environ, {"AIHUBMIX_API_KEY_TEST": "sk-test"}), \
             patch("src.aihubmix_client.urlopen", return_value=FakeHTTPResponse(response)):
            result = client.preflight()
        self.assertEqual("blocked", result["status"])
        self.assertIn("Structured response check failed", result["blocker"])

    def test_provider_factory_keeps_ollama_and_adds_aihubmix(self):
        from src.ollama_client import OllamaClient
        local = create_model_client({"model": "llama3.1:8b", "base_url": "http://localhost:11434"})
        cloud = create_model_client(self.config)
        self.assertIsInstance(local, OllamaClient)
        self.assertIsInstance(cloud, AIHubMixClient)


    def test_evaluator_reads_token_usage_from_openai_compatible_response(self):
        call = {"response": {"usage": {"prompt_tokens": 123, "completion_tokens": 45, "total_tokens": 168}}}
        self.assertEqual(123, _usage(call, "prompt_eval_count"))
        self.assertEqual(45, _usage(call, "eval_count"))

    def test_evaluator_keeps_ollama_token_usage_compatible(self):
        call = {"response": {"prompt_eval_count": 20, "eval_count": 8}}
        self.assertEqual(20, _usage(call, "prompt_eval_count"))
        self.assertEqual(8, _usage(call, "eval_count"))

    def test_unknown_provider_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unsupported model provider"):
            create_model_client({"provider": "unknown"})


if __name__ == "__main__":
    unittest.main()
