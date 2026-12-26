from __future__ import annotations

import contextlib
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

from knowledge_ark.config import Settings
from knowledge_ark.providers import (
    HashingEmbedder,
    OllamaEmbedder,
    OllamaLLM,
    OpenAICompatibleLLM,
    OpenAIEmbedder,
    ProviderError,
    build_embedder,
    build_llm,
)
from knowledge_ark.tools import build_tool_registry, format_number, safe_calculate

from tests.helpers import make_kb, workspace


class _StubHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):  # noqa: A002
        return

    def _handle(self, method: str) -> None:
        server = self.server
        length = int(self.headers.get("Content-Length") or "0")
        raw = self.rfile.read(length) if length else b""
        body = None
        if raw:
            try:
                body = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                body = raw
        server.requests.append(
            {
                "method": method,
                "path": self.path,
                "body": body,
                "headers": {key.lower(): value for key, value in self.headers.items()},
            }
        )
        path = unquote(urlsplit(self.path).path)
        route = server.routes.get((method, path))
        if route is None:
            status, payload = 404, {"error": "not found"}
        elif callable(route):
            status, payload = route(body, self.headers)
        else:
            status, payload = route
        if isinstance(payload, bytes):
            data = payload
            content_type = "application/json"
        else:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            content_type = "application/json; charset=utf-8"
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802
        self._handle("GET")

    def do_POST(self):  # noqa: N802
        self._handle("POST")


@contextlib.contextmanager
def http_stub():
    class StubServer(ThreadingHTTPServer):
        daemon_threads = True

    server = StubServer(("127.0.0.1", 0), _StubHandler)
    server.routes = {}
    server.requests = []
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


class ProviderTests(unittest.TestCase):
    def test_hashing_embedder_is_deterministic_and_normalised(self) -> None:
        embedder = HashingEmbedder(96)
        first = embedder.embed(["员工年假", "annual leave"])
        second = embedder.embed(["员工年假", "annual leave"])
        self.assertEqual(first, second)
        self.assertEqual(len(first[0]), 96)
        self.assertAlmostEqual(sum(value * value for value in first[0]), 1.0, places=6)
        self.assertEqual(embedder.embed([""])[0], [0.0] * 96)
        self.assertEqual(embedder.signature, "hashing:96:v2")
        self.assertIsInstance(build_embedder(Settings(embedding_dimensions=64)), HashingEmbedder)
        self.assertIsNone(build_llm(Settings()))

    def test_ollama_llm_request_and_response(self) -> None:
        with http_stub() as (base, server):
            server.routes[("POST", "/api/chat")] = (
                200,
                {"message": {"role": "assistant", "content": "  你好  "}},
            )
            settings = Settings(llm_provider="ollama", llm_base_url=base, llm_model="qwen-test")
            provider = build_llm(settings)
            self.assertIsInstance(provider, OllamaLLM)
            self.assertEqual(
                provider.chat([{"role": "user", "content": "hi"}], json_mode=True), "你好"
            )
            request = server.requests[-1]
            self.assertEqual(request["path"], "/api/chat")
            self.assertEqual(request["body"]["model"], "qwen-test")
            self.assertEqual(request["body"]["format"], "json")
            self.assertFalse(request["body"]["stream"])
            self.assertEqual(request["body"]["options"]["temperature"], 0.1)
            self.assertEqual(request["body"]["messages"], [{"role": "user", "content": "hi"}])

            server.routes[("POST", "/api/chat")] = (500, {"error": "boom"})
            with self.assertRaises(ProviderError):
                provider.chat([{"role": "user", "content": "hi"}])
            server.routes[("POST", "/api/chat")] = (200, {"unexpected": True})
            with self.assertRaises(ProviderError):
                provider.chat([{"role": "user", "content": "hi"}])
            server.routes[("POST", "/api/chat")] = (200, b"not json")
            with self.assertRaises(ProviderError):
                provider.chat([{"role": "user", "content": "hi"}])

    def test_openai_compatible_llm_request_and_auth(self) -> None:
        with http_stub() as (base, server):
            server.routes[("POST", "/v1/chat/completions")] = (
                200,
                {"choices": [{"message": {"content": "回答内容"}}]},
            )
            settings = Settings(
                llm_provider="openai_compatible",
                llm_base_url=f"{base}/v1",
                llm_model="qwen2.5-7b-instruct",
                llm_api_key="test-secret",
            )
            provider = build_llm(settings)
            self.assertIsInstance(provider, OpenAICompatibleLLM)
            self.assertEqual(
                provider.chat([{"role": "user", "content": "hi"}], json_mode=True),
                "回答内容",
            )
            request = server.requests[-1]
            self.assertEqual(request["path"], "/v1/chat/completions")
            self.assertEqual(request["headers"]["authorization"], "Bearer test-secret")
            self.assertEqual(request["body"]["model"], "qwen2.5-7b-instruct")
            self.assertEqual(request["body"]["response_format"], {"type": "json_object"})
            self.assertFalse(request["body"]["stream"])

    def test_ollama_and_openai_compatible_embeddings(self) -> None:
        with http_stub() as (base, server):
            server.routes[("POST", "/api/embed")] = (
                200,
                {"embeddings": [[3, 4], [0, 2]]},
            )
            ollama = build_embedder(
                Settings(embedding_provider="ollama", llm_base_url=base, embedding_model="embed-test")
            )
            self.assertIsInstance(ollama, OllamaEmbedder)
            vectors = ollama.embed(["a", "b"])
            self.assertEqual(vectors, [[0.6, 0.8], [0.0, 1.0]])
            request = server.requests[-1]
            self.assertEqual(request["path"], "/api/embed")
            self.assertEqual(request["body"], {"model": "embed-test", "input": ["a", "b"]})
            self.assertEqual(ollama.signature, "ollama:embed-test")

            server.routes[("POST", "/v1/embeddings")] = (
                200,
                {
                    "data": [
                        {"index": 1, "embedding": [0, 5]},
                        {"index": 0, "embedding": [5, 0]},
                    ]
                },
            )
            openai = build_embedder(
                Settings(
                    embedding_provider="openai_compatible",
                    embedding_base_url=f"{base}/v1",
                    embedding_model="embed-test",
                    embedding_api_key="embed-key",
                )
            )
            self.assertIsInstance(openai, OpenAIEmbedder)
            self.assertEqual(openai.embed(["a", "b"]), [[1.0, 0.0], [0.0, 1.0]])
            request = server.requests[-1]
            self.assertEqual(request["path"], "/v1/embeddings")
            self.assertEqual(request["headers"]["authorization"], "Bearer embed-key")
            self.assertEqual(request["body"]["input"], ["a", "b"])
            self.assertEqual(openai.signature, "openai_compatible:embed-test")

            server.routes[("POST", "/api/embed")] = (200, {"embeddings": [[1, 2]]})
            with self.assertRaises(ProviderError):
                ollama.embed(["a", "b"])


class ToolTests(unittest.TestCase):
    def test_registry_tool_calling_and_network_feature_flags(self) -> None:
        with workspace("tools") as root:
            settings, kb = make_kb(
                root,
                {"leave.md": "# 假期制度\n\n## 年假\n员工入职满一年后，每年享有 5 天年假。\n"},
            )
            sink = []
            registry = build_tool_registry(settings, kb, evidence_sink=sink)
            self.assertEqual(
                registry.names(), ["local_search", "read_document", "current_time", "calculator"]
            )
            ok, observation, data = registry.call("local_search", {"query": "年假", "top_k": 2})
            self.assertTrue(ok)
            self.assertIn("5 天", observation)
            self.assertEqual(len(data["hits"]), 1)
            self.assertEqual(len(sink), 1)
            doc_id = data["hits"][0]["doc_id"]
            ok, _, data = registry.call("read_document", {"doc_id": doc_id, "limit": 1})
            self.assertTrue(ok)
            self.assertEqual(data["document"]["title"], "假期制度")

            ok, _, data = registry.call("current_time", {"timezone": "Asia/Shanghai"})
            self.assertTrue(ok)
            self.assertEqual(data["timezone"], "Asia/Shanghai")
            self.assertRegex(data["iso"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+08:00$")
            ok, observation, _ = registry.call("current_time", {"timezone": "No/Such_Zone"})
            self.assertFalse(ok)
            self.assertIn("时区", observation)

            ok, observation, data = registry.call("calculator", {"expression": "(1280*0.85+60)/2"})
            self.assertTrue(ok)
            self.assertEqual(data["result"], 574)
            self.assertEqual(data["display"], "574")
            ok, observation, _ = registry.call("calculator", {"expression": "__import__('os').system('whoami')"})
            self.assertFalse(ok)
            self.assertIn("工具执行失败", observation)
            ok, observation, _ = registry.call("not_a_tool", {})
            self.assertFalse(ok)
            self.assertIn("未知工具", observation)

    def test_optional_web_search_and_weather_tools(self) -> None:
        with http_stub() as (base, server), workspace("tools-net") as root:
            server.routes[("GET", "/search")] = (
                200,
                {
                    "results": [
                        {"title": "结果一", "url": "https://example.com/a", "content": "网页摘要一"},
                        {"title": "结果二", "url": "https://example.com/b", "content": "网页摘要二"},
                    ]
                },
            )
            server.routes[("GET", "/weather/上海")] = (
                200,
                {
                    "current_condition": [
                        {
                            "temp_C": "21",
                            "FeelsLikeC": "20",
                            "weatherDesc": [{"value": "多云"}],
                            "humidity": "65",
                            "windspeedKmph": "12",
                        }
                    ]
                },
            )
            settings, kb = make_kb(
                root,
                {"leave.md": "# 假期制度\n\n## 年假\n5 天年假。\n"},
                enable_web_search=True,
                search_endpoint=f"{base}/search",
                enable_weather=True,
                weather_endpoint=f"{base}/weather",
            )
            registry = build_tool_registry(settings, kb)
            self.assertIn("web_search", registry.names())
            self.assertIn("weather", registry.names())
            ok, observation, data = registry.call("web_search", {"query": "最新消息"})
            self.assertTrue(ok)
            self.assertEqual(len(data["results"]), 2)
            self.assertEqual(data["results"][0]["title"], "结果一")
            request = server.requests[-1]
            self.assertIn("q=%E6%9C%80%E6%96%B0%E6%B6%88%E6%81%AF", request["path"])
            self.assertIn("format=json", request["path"])

            ok, observation, data = registry.call("weather", {"city": "上海"})
            self.assertTrue(ok)
            self.assertEqual(data["city"], "上海")
            self.assertEqual(data["description"], "多云")
            self.assertEqual(data["temperature_c"], 21.0)
            self.assertEqual(data["humidity_percent"], 65.0)

            server.routes.pop(("GET", "/weather/上海"))
            ok, observation, _ = registry.call("weather", {"city": "上海"})
            self.assertFalse(ok)
            self.assertIn("工具执行失败", observation)

    def test_network_tools_are_not_registered_when_disabled(self) -> None:
        with workspace("tools-off") as root:
            settings, kb = make_kb(root, None)
            registry = build_tool_registry(settings, kb)
            self.assertNotIn("web_search", registry.names())
            self.assertNotIn("weather", registry.names())


if __name__ == "__main__":
    unittest.main()
