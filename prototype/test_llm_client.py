"""Replaceable persona model transport, endpoint boundaries and key isolation."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from connection_settings import ConnectionSettings
from llm_client import CompatibleChatClient, LLMError, create_chat_model, validate_base_url
from test_dialogue import Opener, KEY


class ModelTests(unittest.TestCase):
    def test_local_persona_contract_has_no_deepseek_fields_or_auth_when_empty(self):
        opener = Opener({"choices": [{"finish_reason": "stop", "message": {"content": "我听着呢。"}}]})
        client = CompatibleChatClient(model="my-yangyang-lora", opener=opener)
        self.assertEqual(client.complete_text([{"role": "user", "content": "你好"}]), "我听着呢。")
        request = opener.calls[0][0]
        body = json.loads(request.data)
        self.assertEqual(request.full_url, "http://127.0.0.1:8000/v1/chat/completions")
        self.assertEqual(body["model"], "my-yangyang-lora")
        self.assertNotIn("thinking", body)
        self.assertNotIn("response_format", body)
        self.assertIsNone(request.get_header("Authorization"))

    def test_https_remote_and_loopback_http_allowed(self):
        for url in ("https://models.example/v1/", "http://localhost:8000/v1", "http://[::1]:8000/v1"):
            self.assertEqual(validate_base_url(url), url.rstrip("/"))

    def test_credentials_query_fragment_and_remote_plaintext_rejected(self):
        for url in ("http://remote.example/v1", "https://key@models.example/v1", "file:///tmp/model", "https://a/v1?key=secret", "https://a/#fragment", "https://a:bad"):
            with self.subTest(url=url), self.assertRaises(LLMError):
                validate_base_url(url)

    def test_malformed_and_truncated_results_rejected(self):
        for reply in ({}, {"choices": [{"finish_reason": "length", "message": {"content": "一半"}}]},
                      {"choices": [{"finish_reason": "stop", "message": {"content": ""}}]}):
            with self.assertRaises(LLMError):
                CompatibleChatClient(opener=Opener(reply)).complete_text([])

    def test_cancel_prevents_request(self):
        cancel = threading.Event(); cancel.set()
        opener = Opener({})
        with self.assertRaises(InterruptedError):
            CompatibleChatClient(opener=opener).complete_text([], cancel)
        self.assertEqual(opener.calls, [])

    def test_provider_credentials_are_isolated_and_custom_model_persists(self):
        with tempfile.TemporaryDirectory(prefix="model-check-",dir=Path(__file__).parent) as folder:
            cloud = ConnectionSettings(Path(folder)/"cloud.json")
            local = ConnectionSettings(Path(folder)/"local.json", persona=True)
            cloud._session_key = KEY
            cloud.values["provider"] = "compatible"
            local.values["model"] = "own-finetuned-yangyang"
            local.save()
            with patch.dict("os.environ", {"DEEPSEEK_API_KEY": KEY, "PERSONA_API_KEY": ""}):
                client = create_chat_model(cloud, local)
                self.assertEqual(client._key, "")
                self.assertEqual(client.model, "own-finetuned-yangyang")
                self.assertEqual(ConnectionSettings(local.path,persona=True).values["model"], client.model)

    def test_factory_keeps_deepseek_as_default(self):
        with tempfile.TemporaryDirectory(prefix="model-check-",dir=Path(__file__).parent) as folder:
            settings = ConnectionSettings(Path(folder)/"settings.json")
            settings._session_key = KEY
            self.assertEqual(type(create_chat_model(settings)).__name__, "DeepSeekClient")

    def test_real_loopback_transport_accepts_finetuned_model_and_retrieval_context(self):
        received = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass
            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                received.append((self.path, payload, self.headers.get("Authorization")))
                data = json.dumps({"choices": [{"finish_reason": "stop", "message": {"content": "我会先听你说。"}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers(); self.wfile.write(data)
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            client = CompatibleChatClient(model="yy-finetuned", base_url=f"http://127.0.0.1:{server.server_port}/v1")
            messages = [{"role": "system", "content": "仅依据已解锁资料。"}, {"role": "user", "content": "我有些难过"}]
            self.assertEqual(client.complete_text(messages), "我会先听你说。")
            self.assertEqual(received[0], ("/v1/chat/completions", {
                "model": "yy-finetuned", "messages": messages, "temperature": .65,
                "max_tokens": 900, "stream": False}, None))
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
