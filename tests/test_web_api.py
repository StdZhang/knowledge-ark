from __future__ import annotations

import contextlib
import json
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from knowledge_ark.web import server as web_server

from tests.helpers import make_settings, workspace, write_docs

LEAVE = (
    "# 员工假期制度\n\n## 年假\n员工入职满一年后，每年享有 5 天年假。\n\n"
    "## 病假\n员工每年享有 10 天带薪病假。\n"
)
TRAVEL = "# 差旅制度\n\n## 住宿\n北京、上海、广州、深圳等一线城市住宿费上限为每晚 600 元。\n"


@contextlib.contextmanager
def running_app(root: Path, docs: dict[str, str] | None = None, **overrides):
    if docs:
        write_docs(root, docs)
    values = {"auth_enabled": False}
    values.update(overrides)
    settings = make_settings(root, **values)
    old_delay = web_server.STREAM_DELAY_SECONDS
    web_server.STREAM_DELAY_SECONDS = 0.0
    server = web_server.create_server(settings, port=0)
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
    )
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        yield base, server, settings
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
        web_server.STREAM_DELAY_SECONDS = old_delay


def http_request(
    base: str,
    method: str,
    path: str,
    *,
    json_body=None,
    raw_body: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    request_headers = dict(headers or {})
    data: bytes | None = None
    if json_body is not None:
        data = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
        request_headers.setdefault("Content-Type", "application/json")
    elif raw_body is not None:
        data = raw_body
        request_headers.setdefault("Content-Type", "application/octet-stream")
    request = Request(base + path, data=data, headers=request_headers, method=method)
    try:
        with urlopen(request, timeout=15) as response:
            body = response.read()
            status = response.status
            response_headers = {key.lower(): value for key, value in response.headers.items()}
    except HTTPError as exc:
        body = exc.read()
        status = exc.code
        response_headers = {key.lower(): value for key, value in exc.headers.items()}
    return status, response_headers, body


def parse_json(body: bytes) -> dict:
    return json.loads(body.decode("utf-8"))


class WebApiTests(unittest.TestCase):
    def test_static_assets_health_and_bootstrap(self) -> None:
        with workspace("web-static") as root, running_app(
            root, {"leave.md": LEAVE, "travel.md": TRAVEL}
        ) as (base, _server, _settings):
            status, headers, body = http_request(base, "GET", "/")
            self.assertEqual(status, 200)
            self.assertIn("text/html", headers["content-type"])
            self.assertIn("default-src 'self'", headers["content-security-policy"])
            self.assertEqual(headers["x-content-type-options"], "nosniff")
            self.assertIn("知源", body.decode("utf-8"))
            self.assertIn("证据与轨迹", body.decode("utf-8"))

            status, headers, body = http_request(base, "GET", "/assets/app.js")
            self.assertEqual(status, 200)
            self.assertIn("javascript", headers["content-type"])
            self.assertIn(b"DOMContentLoaded", body)
            status, _headers, _body = http_request(base, "GET", "/assets/app.css")
            self.assertEqual(status, 200)

            for path in ("/assets/..%2fserver.py", "/assets/%2e%2e/index.html", "/api/unknown"):
                with self.subTest(path=path):
                    status, _headers, body = http_request(base, "GET", path)
                    self.assertEqual(status, 404)
                    self.assertIn("error", parse_json(body))

            status, _headers, body = http_request(base, "GET", "/api/health")
            health = parse_json(body)
            self.assertEqual(status, 200)
            self.assertEqual(health["status"], "ok")
            self.assertEqual(health["documents"], 2)

            status, _headers, body = http_request(base, "GET", "/api/bootstrap")
            bootstrap = parse_json(body)
            self.assertEqual(status, 200)
            self.assertEqual(bootstrap["app"]["name"], "知源 Knowledge Ark")
            self.assertEqual(bootstrap["stats"]["documents"], 2)
            self.assertEqual(len(bootstrap["documents"]), 2)
            self.assertEqual(bootstrap["sessions"], [])
            self.assertEqual(
                [tool["name"] for tool in bootstrap["tools"]],
                ["local_search", "read_document", "current_time", "calculator"],
            )
            self.assertEqual(bootstrap["config"]["llm_provider"], "extractive")
            self.assertTrue(bootstrap["config"]["supported_extensions"])

    def test_chat_sessions_followup_and_delete(self) -> None:
        with workspace("web-chat") as root, running_app(root, {"leave.md": LEAVE}) as (base, _server, _settings):
            status, _headers, body = http_request(
                base,
                "POST",
                "/api/chat",
                json_body={"question": "员工入职满一年后，每年有几天年假？"},
            )
            first = parse_json(body)
            self.assertEqual(status, 200)
            self.assertEqual(first["route"], "rag")
            self.assertIn("5 天", first["answer"])
            session_id = first["session_id"]
            self.assertTrue(session_id)

            status, _headers, body = http_request(base, "GET", f"/api/sessions/{session_id}")
            session = parse_json(body)
            self.assertEqual(status, 200)
            self.assertEqual(len(session["messages"]), 2)
            self.assertEqual(session["messages"][0]["role"], "user")
            self.assertEqual(session["messages"][1]["meta"]["answer_mode"], "extractive_rag")

            status, _headers, body = http_request(base, "GET", "/api/sessions")
            self.assertEqual(status, 200)
            self.assertEqual(len(parse_json(body)["sessions"]), 1)

            status, _headers, body = http_request(
                base,
                "POST",
                "/api/chat",
                json_body={"question": "那病假呢？", "session_id": session_id},
            )
            second = parse_json(body)
            self.assertEqual(status, 200)
            self.assertEqual(second["session_id"], session_id)
            self.assertIn("10 天", second["answer"])
            self.assertIn("年假", second["resolved_query"])

            status, _headers, body = http_request(base, "GET", f"/api/sessions/{session_id}")
            self.assertEqual(len(parse_json(body)["messages"]), 4)
            status, _headers, body = http_request(base, "DELETE", f"/api/sessions/{session_id}")
            self.assertEqual(status, 200)
            self.assertTrue(parse_json(body)["deleted"])
            status, _headers, _body = http_request(base, "GET", f"/api/sessions/{session_id}")
            self.assertEqual(status, 404)
            status, _headers, _body = http_request(base, "DELETE", f"/api/sessions/{session_id}")
            self.assertEqual(status, 404)

    def test_ndjson_stream_contains_stages_tokens_and_result(self) -> None:
        with workspace("web-stream") as root, running_app(root, {"leave.md": LEAVE}) as (base, _server, _settings):
            status, headers, body = http_request(
                base,
                "POST",
                "/api/chat/stream",
                json_body={"question": "员工入职满一年后，每年有几天年假？"},
            )
            self.assertEqual(status, 200)
            self.assertIn("application/x-ndjson", headers["content-type"])
            events = [json.loads(line) for line in body.decode("utf-8").splitlines() if line.strip()]
            types = [event["type"] for event in events]
            self.assertIn("stage", types)
            self.assertIn("token", types)
            self.assertEqual(types[-1], "result")
            tokens = "".join(event["text"] for event in events if event["type"] == "token")
            result = next(event["data"] for event in events if event["type"] == "result")
            self.assertEqual(tokens, result["answer"])
            self.assertIn("5 天", result["answer"])
            self.assertEqual(result["route"], "rag")
            self.assertEqual(result["answer_mode"], "extractive_rag")
            session_id = result["session_id"]
            self.assertTrue(session_id)
            status, _headers, body = http_request(base, "GET", f"/api/sessions/{session_id}")
            self.assertEqual(len(parse_json(body)["messages"]), 2)

    def test_request_validation(self) -> None:
        with workspace("web-validate") as root, running_app(root, {"leave.md": LEAVE}) as (base, _server, _settings):
            cases = [
                ("POST", "/api/chat", None, b"{not json", 400),
                ("POST", "/api/chat", {"question": ""}, None, 400),
                ("POST", "/api/chat", {"question": "x" * 4001}, None, 400),
                ("POST", "/api/chat", {"question": "正常问题", "session_id": "bad id!"}, None, 400),
                ("POST", "/api/chat", {"question": 123}, None, 400),
                ("POST", "/api/unknown", {}, None, 404),
                ("GET", "/api/sessions/bad!id", None, None, 400),
            ]
            for method, path, json_body, raw_body, expected in cases:
                with self.subTest(path=path, json_body=str(json_body)[:50]):
                    status, _headers, body = http_request(
                        base, method, path, json_body=json_body, raw_body=raw_body
                    )
                    self.assertEqual(status, expected)
                    self.assertIn("error", parse_json(body))

            # JSON body larger than MAX_JSON_BODY is rejected before parsing.
            huge = b'{"question":"' + b"x" * (web_server.MAX_JSON_BODY + 50) + b'"}'
            status, _headers, body = http_request(
                base,
                "POST",
                "/api/chat",
                raw_body=huge,
                headers={"Content-Type": "application/json", "Connection": "close"},
            )
            self.assertEqual(status, 413)
            self.assertIn("error", parse_json(body))

    def test_upload_ask_remove_and_reindex(self) -> None:
        with workspace("web-docs") as root, running_app(root, {"leave.md": LEAVE}) as (base, _server, settings):
            upload_text = "# 远程办公补充规定\n\n远程办公每月最多 4 天，需提前申请。\n".encode("utf-8")
            status, _headers, body = http_request(
                base, "POST", "/api/documents?filename=remote.md", raw_body=upload_text
            )
            payload = parse_json(body)
            self.assertEqual(status, 201)
            self.assertEqual(payload["saved"]["source"], "uploads/remote.md")
            self.assertEqual(payload["stats"]["documents"], 2)
            self.assertTrue((root / "knowledge" / "uploads" / "remote.md").is_file())
            document_id = payload["document"]["id"]

            status, _headers, body = http_request(
                base, "POST", "/api/chat", json_body={"question": "远程办公每月最多几天？"}
            )
            self.assertEqual(status, 200)
            self.assertIn("4 天", parse_json(body)["answer"])

            status, _headers, body = http_request(base, "GET", "/api/documents")
            self.assertEqual(status, 200)
            self.assertEqual(len(parse_json(body)["documents"]), 2)

            status, _headers, body = http_request(
                base, "DELETE", f"/api/documents/{document_id}"
            )
            self.assertEqual(status, 200)
            self.assertTrue(parse_json(body)["ok"])
            self.assertFalse((root / "knowledge" / "uploads" / "remote.md").exists())
            status, _headers, body = http_request(base, "GET", "/api/stats")
            self.assertEqual(parse_json(body)["documents"], 1)
            status, _headers, _body = http_request(
                base, "DELETE", f"/api/documents/{document_id}"
            )
            self.assertEqual(status, 404)

            (root / "knowledge" / "manual.md").write_text("# 手工新增\n\n内容是 99。\n", encoding="utf-8")
            status, _headers, body = http_request(
                base, "POST", "/api/reindex", json_body={"force": False}
            )
            self.assertEqual(status, 200)
            self.assertTrue(parse_json(body)["result"]["changed"])
            self.assertEqual(parse_json(body)["stats"]["documents"], 2)

    def test_upload_validation_and_traversal_sanitisation(self) -> None:
        with workspace("web-upload") as root, running_app(root, {}) as (base, _server, _settings):
            status, _headers, body = http_request(
                base,
                "POST",
                "/api/documents?filename=..%2f..%2fescape.md",
                raw_body=b"#" + "安全".encode("utf-8"),
            )
            self.assertEqual(status, 201)
            self.assertEqual(parse_json(body)["saved"]["source"], "uploads/escape.md")
            self.assertFalse((root / "escape.md").exists())
            status, _headers, body = http_request(
                base, "POST", "/api/documents?filename=bad.exe", raw_body=b"MZ"
            )
            self.assertEqual(status, 400)
            self.assertIn("不支持", parse_json(body)["error"])
            status, _headers, body = http_request(
                base, "POST", "/api/documents?filename=broken.docx", raw_body=b"not zip"
            )
            self.assertEqual(status, 422)
            self.assertIn("error", parse_json(body))
            status, _headers, body = http_request(base, "POST", "/api/documents", raw_body=b"x")
            self.assertEqual(status, 400)
            status, _headers, body = http_request(
                base, "POST", "/api/documents?filename=empty.md", raw_body=b""
            )
            self.assertEqual(status, 400)

    def test_oversize_upload_is_rejected(self) -> None:
        with workspace("web-upload-limit") as root, running_app(
            root, {}, max_upload_mb=1
        ) as (base, _server, _settings):
            status, _headers, body = http_request(
                base,
                "POST",
                "/api/documents?filename=big.txt",
                raw_body=b"x" * (1024 * 1024 + 1),
                headers={"Content-Type": "application/octet-stream", "Connection": "close"},
            )
            self.assertEqual(status, 413)
            self.assertIn("上限", parse_json(body)["error"])


if __name__ == "__main__":
    unittest.main()
