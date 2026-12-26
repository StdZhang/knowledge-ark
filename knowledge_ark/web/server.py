"""Zero-dependency local HTTP API and web UI for Knowledge Ark.

The web service now has a small local login layer: employees can chat and read
knowledge documents; only the boss (admin) and manager roles may upload, delete
or reindex.  The CLI remains a trusted local tool.  This is still a local-first
reference app, not an internet-facing identity service.
"""

from __future__ import annotations

import hmac
import json
import mimetypes
import re
import sys
import threading
import time
import webbrowser
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from .. import __version__
from ..agent import KnowledgeAgent
from ..auth import AuthStore, can_manage_documents
from ..config import Settings
from ..conversation import looks_like_internal_question
from ..knowledge import DocumentNotFoundError, KnowledgeBase, KnowledgeBaseError
from ..loaders import (
    SUPPORTED_EXTENSIONS,
    DocumentParseError,
    UnsupportedFormatError,
)
from ..memory import MemoryStore
from ..providers import ProviderError
from ..questions import (
    QuestionNotFoundError,
    QuestionPermissionError,
    QuestionStateError,
    QuestionStore,
    build_faq_document,
)
from ..tools import build_tool_registry

STATIC_DIR = Path(__file__).resolve().parent / "static"
MAX_JSON_BODY = 128 * 1024
STREAM_DELAY_SECONDS = 0.008
SESSION_COOKIE = "ka_session"
_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_QUESTION_ACTION_RE = re.compile(
    r"^/api/questions/([A-Za-z0-9_-]{1,64})/(answer|escalate|publish)$"
)
_STATIC_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".json": "application/json; charset=utf-8",
}


class ApiError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


class Application:
    """Shared application state for one server process."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.kb = KnowledgeBase(settings)
        self.memory = MemoryStore(settings.memory_db)
        self.questions = QuestionStore(
            settings.questions_db,
            hot_count=settings.faq_hot_count,
            hot_askers=settings.faq_hot_askers,
        )
        self.agent = KnowledgeAgent(settings, self.kb, self.memory)
        self.auth: AuthStore | None = (
            AuthStore(settings.auth_db, settings) if settings.auth_enabled else None
        )
        self.boot_error: str | None = None
        try:
            self.kb.ensure_ready()
        except Exception as exc:
            self.boot_error = str(exc)

    def auth_options(self) -> dict[str, Any]:
        accounts: list[dict[str, Any]] = []
        if self.settings.auth_enabled and self.settings.auth_seed_demo_users:
            defaults = self.settings.demo_passwords_are_default
            for username, display_name, role, role_label, password in (
                ("admin", "陈老板", "admin", "老板", self.settings.demo_admin_password),
                ("manager", "李经理", "manager", "经理", self.settings.demo_manager_password),
                ("employee", "小星", "employee", "员工", self.settings.demo_employee_password),
            ):
                accounts.append(
                    {
                        "username": username,
                        "display_name": display_name,
                        "role": role,
                        "role_label": role_label,
                        "password": password if defaults else None,
                    }
                )
        return {"auth_required": self.settings.auth_enabled, "demo_accounts": accounts}

    def bootstrap(self, user: dict[str, Any]) -> dict[str, Any]:
        stats = self.kb.stats()
        registry = build_tool_registry(self.settings, self.kb)
        return {
            "app": {
                "name": "知源 Knowledge Ark",
                "version": __version__,
                "mode_label": self.settings.llm_label,
                "mode_badge": self.settings.mode_badge,
                "embedding_label": self.settings.embedding_label,
            },
            "user": user,
            "permissions": {
                "manage_documents": bool(user.get("can_manage_documents")),
                "view_documents": True,
                "manage_questions": bool(user.get("can_manage_documents")),
                "view_questions": True,
            },
            "auth": {"enabled": self.settings.auth_enabled},
            "stats": stats,
            "documents": self.kb.list_documents(),
            "sessions": self.memory.list_sessions(limit=40, owner_id=user["id"]),
            "tools": registry.descriptions(),
            "config": {
                "llm_provider": self.settings.llm_provider,
                "llm_model": self.settings.llm_model if self.settings.is_generative else None,
                "llm_label": self.settings.llm_label,
                "embedding": self.settings.embedding_label,
                "top_k": self.settings.top_k,
                "bm25_weight": self.settings.bm25_weight,
                "vector_weight": self.settings.vector_weight,
                "max_steps": self.settings.max_steps,
                "max_upload_mb": self.settings.max_upload_mb,
                "enable_web_search": self.settings.enable_web_search,
                "enable_weather": self.settings.enable_weather,
                "faq_hot_count": self.settings.faq_hot_count,
                "faq_hot_askers": self.settings.faq_hot_askers,
                "auth_enabled": self.settings.auth_enabled,
                "docs_dir": str(self.settings.docs_dir),
                "supported_extensions": sorted(SUPPORTED_EXTENSIONS),
                "boot_error": self.boot_error,
            },
        }

    def record_web_answer(
        self, user: dict[str, Any], question: str, result: dict[str, Any]
    ) -> dict[str, Any]:
        """Collect a web question and open/link a human follow-up when needed."""

        # The desk is for employee questions.  Managers/bosses asking their own
        # questions should not open tickets assigned to themselves.
        if str(user.get("role") or "") != "employee":
            return result
        route = str(result.get("route") or "")
        if route == "chat":
            return result
        needs_ticket = route in {"insufficient", "max_steps"}
        internal = looks_like_internal_question(question)
        if not (internal or needs_ticket):
            return result
        try:
            info = self.questions.record_question(
                question,
                user,
                needs_ticket=needs_ticket,
            )
            result["question_category"] = info["category"]
            result["question_event"] = {
                "id": info["event_id"],
                "outcome": info["outcome"],
            }
            if info.get("ticket"):
                result["question_ticket"] = info["ticket"]
            if result.get("session_id"):
                self.memory.update_last_assistant_meta(
                    str(result["session_id"]), result, owner_id=user["id"]
                )
        except Exception as exc:  # collecting must never break the answer itself
            result.setdefault("warnings", []).append(f"问题分类/转交记录失败：{exc}")
        return result

    def publish_faq(self, ticket_id: str, actor: dict[str, Any]) -> dict[str, Any]:
        """Turn an answered ticket into a grounded FAQ document."""

        ticket = self.questions.get_ticket(ticket_id)
        if ticket is None:
            raise QuestionNotFoundError("问题不存在")
        if str(ticket.get("status")) != "answered":
            raise QuestionStateError("先回复员工，再补充到资料库")
        if ticket.get("published_source"):
            return {
                "published": False,
                "already_published": True,
                "source": ticket["published_source"],
                "title": ticket.get("published_title"),
                "ticket": ticket,
                "stats": self.kb.stats(),
            }
        counts = self.questions.counts_for_normalized(str(ticket["normalized"]))
        document = build_faq_document(ticket, counts, actor)
        saved = self.kb.add_bytes(
            document["filename"], document["text"].encode("utf-8")
        )
        updated = self.questions.mark_published(
            ticket_id,
            source=saved["source"],
            title=document["title"],
            actor=actor,
        )
        entry = next(
            (
                item
                for item in self.kb.list_documents()
                if item.get("source") == saved["source"]
            ),
            None,
        )
        return {
            "published": True,
            "already_published": False,
            "source": saved["source"],
            "title": document["title"],
            "ticket": updated,
            "document": entry,
            "stats": self.kb.stats(),
        }


class ArkRequestHandler(BaseHTTPRequestHandler):
    server_version = "KnowledgeArk/1.0"
    protocol_version = "HTTP/1.1"

    @property
    def app(self) -> Application:
        return self.server.app  # type: ignore[attr-defined]

    # --------------------------------------------------------------- plumbing

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; connect-src 'self'; font-src 'self'; base-uri 'none'; "
            "frame-ancestors 'none'",
        )

    def _send_json(
        self, status: int, payload: Any, *, extra_headers: dict[str, str] | None = None
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            if self.close_connection:
                self.send_header("Connection", "close")
            if extra_headers:
                for name, value in extra_headers.items():
                    self.send_header(name, value)
            self._security_headers()
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
            self.close_connection = True

    def _read_json(self, *, optional: bool = False) -> dict[str, Any]:
        raw_length = self.headers.get("Content-Length")
        if raw_length is None or raw_length == "":
            if optional:
                return {}
            raise ApiError(400, "请求体缺失")
        try:
            length = int(raw_length)
        except ValueError as exc:
            raise ApiError(400, "Content-Length 无效") from exc
        if length <= 0:
            self._body_consumed = True
            if optional:
                return {}
            raise ApiError(400, "请求体不能为空")
        if length > MAX_JSON_BODY:
            self._body_consumed = True
            if length <= 2 * 1024 * 1024:
                try:
                    self.rfile.read(length)
                except OSError:
                    pass
            else:
                self.close_connection = True
            raise ApiError(413, "JSON 请求体过大")
        raw = self.rfile.read(length)
        self._body_consumed = True
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ApiError(400, "请求体不是有效 JSON") from exc
        if not isinstance(data, dict):
            raise ApiError(400, "请求体必须是 JSON 对象")
        return data

    def _serve_static(self, relative: str) -> None:
        if relative in {"", "/"}:
            relative = "index.html"
        candidate = (STATIC_DIR / unquote(relative)).resolve()
        root = STATIC_DIR.resolve()
        if not candidate.is_relative_to(root) or not candidate.is_file():
            raise ApiError(404, "文件不存在")
        try:
            body = candidate.read_bytes()
        except OSError as exc:
            raise ApiError(503, "静态资源无法读取") from exc
        content_type = _STATIC_TYPES.get(candidate.suffix.lower()) or (
            mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
        )
        try:
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            self._security_headers()
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
            self.close_connection = True

    def _error_payload(self, status: int, message: str) -> None:
        # If an error is raised before the request body was read (e.g. 401/403
        # or a missing upload filename), drain a small body first.  Closing a
        # socket with unread bytes can make browsers see "connection aborted".
        if not getattr(self, "_body_consumed", True):
            raw_length = self.headers.get("Content-Length")
            try:
                length = int(raw_length) if raw_length else 0
            except ValueError:
                length = -1
            if 0 < length <= 2 * 1024 * 1024:
                try:
                    self.rfile.read(length)
                except OSError:
                    self.close_connection = True
            elif length > 2 * 1024 * 1024 or length < 0:
                self.close_connection = True
            self._body_consumed = True
        self._send_json(status, {"error": message, "status": status})

    # ----------------------------------------------------------- auth helpers

    def _cookie_token(self) -> str | None:
        raw = self.headers.get("Cookie")
        if not raw:
            return None
        cookie = SimpleCookie()
        try:
            cookie.load(raw)
        except CookieError:
            return None
        morsel = cookie.get(SESSION_COOKIE)
        return morsel.value if morsel is not None else None

    def _require_user(self) -> dict[str, Any]:
        if not self.app.settings.auth_enabled:
            return {
                "id": "local",
                "username": "local",
                "display_name": "本地用户",
                "role": "admin",
                "role_label": "老板",
                "can_manage_documents": True,
            }
        token = self._cookie_token()
        user = self.app.auth.user_for_token(token) if self.app.auth and token else None
        if user is None:
            raise ApiError(401, "请先登录")
        return user

    @staticmethod
    def _require_manager(user: dict[str, Any]) -> None:
        if not can_manage_documents(user.get("role")):
            raise ApiError(403, "仅老板或经理可以上传、删除或重建资料")

    def _handle_login(self) -> None:
        if not self.app.settings.auth_enabled or self.app.auth is None:
            raise ApiError(400, "当前未启用登录")
        data = self._read_json()
        username = data.get("username")
        password = data.get("password")
        if not isinstance(username, str) or not isinstance(password, str) or not username.strip() or not password:
            raise ApiError(400, "请输入用户名和密码")
        user = self.app.auth.authenticate(username, password)
        if user is None:
            raise ApiError(401, "用户名或密码不正确")
        token = self.app.auth.create_session(user["id"])
        max_age = max(1, int(self.app.settings.auth_session_hours)) * 3600
        cookie = (
            f"{SESSION_COOKIE}={token}; HttpOnly; SameSite=Lax; Path=/; Max-Age={max_age}"
        )
        self._send_json(200, {"ok": True, "user": user}, extra_headers={"Set-Cookie": cookie})
        if self.app.settings.auth_enabled:
            self.close_connection = False

    def _handle_logout(self) -> None:
        if self.app.settings.auth_enabled and self.app.auth is not None:
            token = self._cookie_token()
            if token:
                self.app.auth.revoke_session(token)
        cookie = f"{SESSION_COOKIE}=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0"
        self._send_json(200, {"ok": True}, extra_headers={"Set-Cookie": cookie})

    def _ensure_session_access(self, user: dict[str, Any], session_id: str | None) -> None:
        if not session_id:
            return
        owner = self.app.memory.session_owner(session_id)
        if owner is not None and owner != user["id"]:
            raise ApiError(404, "会话不存在或无权访问")

    def _parse_session_id(self, value: Any) -> str | None:
        if value is None or value == "":
            return None
        if not isinstance(value, str) or not _SESSION_ID_RE.fullmatch(value):
            raise ApiError(400, "session_id 只能包含字母、数字、下划线和连字符，长度 1-64")
        return value

    def _validate_chat(self, data: dict[str, Any]) -> tuple[str, str | None]:
        question = data.get("question")
        if not isinstance(question, str) or not question.strip():
            raise ApiError(400, "问题不能为空")
        question = question.strip()
        if len(question) > 4000:
            raise ApiError(400, "问题过长（最多 4000 个字符）")
        session_id = self._parse_session_id(data.get("session_id"))
        return question, session_id

    def _ensure_index_for_chat(self) -> None:
        if self.app.kb.needs_reindex:
            try:
                self.app.kb.ensure_ready()
                self.app.boot_error = None
            except Exception as exc:
                raise ApiError(503, f"知识库索引不可用：{exc}") from exc

    # ------------------------------------------------------------------- GET

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlsplit(self.path)
        path = unquote(parsed.path)
        try:
            if path == "/" or path == "/index.html":
                self._serve_static("index.html")
                return
            if path.startswith("/assets/"):
                self._serve_static(path[len("/assets/") :])
                return
            if path == "/api/health":
                stats = self.app.kb.stats()
                self._send_json(
                    200,
                    {
                        "status": "ok" if not self.app.boot_error else "degraded",
                        "version": __version__,
                        "documents": stats["documents"],
                        "chunks": stats["chunks"],
                        "mode": self.app.settings.llm_label,
                        "auth_required": self.app.settings.auth_enabled,
                        "boot_error": self.app.boot_error,
                    },
                )
                return
            if path == "/api/auth/options":
                self._send_json(200, self.app.auth_options())
                return
            if not path.startswith("/api/"):
                raise ApiError(404, "接口不存在")
            user = self._require_user()
            if path == "/api/auth/me":
                self._send_json(200, {"user": user})
                return
            if path == "/api/bootstrap":
                self._send_json(200, self.app.bootstrap(user))
                return
            if path == "/api/questions/mine":
                self._send_json(200, self.app.questions.mine(user["id"]))
                return
            if path == "/api/questions/dashboard":
                if not can_manage_documents(user.get("role")):
                    raise ApiError(403, "仅老板或经理可以查看问题看板")
                self._send_json(200, self.app.questions.dashboard(user))
                return
            if path == "/api/stats":
                self._send_json(200, self.app.kb.stats())
                return
            if path == "/api/documents":
                self._send_json(
                    200,
                    {
                        "documents": self.app.kb.list_documents(),
                        "errors": self.app.kb.stats().get("errors", []),
                    },
                )
                return
            if path.startswith("/api/documents/"):
                doc_id = path[len("/api/documents/") :].strip("/")
                if not doc_id or "/" in doc_id:
                    raise ApiError(400, "文档 ID 无效")
                try:
                    contents = self.app.kb.document_contents(doc_id)
                except DocumentNotFoundError as exc:
                    raise ApiError(404, "资料不存在") from exc
                self._send_json(
                    200,
                    {
                        "document": contents["document"],
                        "chunks": contents["chunks"],
                    },
                )
                return
            if path == "/api/sessions":
                query = parse_qs(parsed.query)
                try:
                    limit = int((query.get("limit") or ["40"])[0])
                except ValueError:
                    limit = 40
                self._send_json(
                    200,
                    {"sessions": self.app.memory.list_sessions(limit=limit, owner_id=user["id"])},
                )
                return
            if path.startswith("/api/sessions/"):
                session_id = path[len("/api/sessions/") :].strip("/")
                if not _SESSION_ID_RE.fullmatch(session_id):
                    raise ApiError(400, "会话 ID 无效")
                session = self.app.memory.get_session(session_id, owner_id=user["id"])
                if session is None:
                    raise ApiError(404, "会话不存在")
                self._send_json(200, session)
                return
            raise ApiError(404, "接口不存在")
        except ApiError as exc:
            self._error_payload(exc.status, exc.message)
        except Exception:
            self._error_payload(500, "服务器内部错误")

    def do_HEAD(self) -> None:  # noqa: N802
        parsed = urlsplit(self.path)
        path = unquote(parsed.path)
        try:
            if path in {"/", "/index.html"}:
                self._serve_static("index.html")
                return
            if path.startswith("/assets/"):
                self._serve_static(path[len("/assets/") :])
                return
            self._send_json(404, {"error": "接口不存在"})
        except ApiError as exc:
            self._error_payload(exc.status, exc.message)

    # ------------------------------------------------------------------ POST

    def do_POST(self) -> None:  # noqa: N802
        self._body_consumed = False
        parsed = urlsplit(self.path)
        path = unquote(parsed.path)
        try:
            if path == "/api/auth/login":
                self._handle_login()
                return
            if not path.startswith("/api/"):
                raise ApiError(404, "接口不存在")
            user = self._require_user()
            if path == "/api/auth/logout":
                self._handle_logout()
                return
            if path == "/api/chat":
                data = self._read_json()
                question, session_id = self._validate_chat(data)
                self._ensure_session_access(user, session_id)
                self._ensure_index_for_chat()
                result = self.app.agent.answer(
                    question,
                    session_id=session_id,
                    persist=True,
                    owner_id=user["id"],
                )
                result = self.app.record_web_answer(user, question, result)
                self._send_json(200, result)
                return
            if path == "/api/chat/stream":
                data = self._read_json()
                question, session_id = self._validate_chat(data)
                self._ensure_session_access(user, session_id)
                self._ensure_index_for_chat()
                self._stream_chat(question, session_id, user)
                return
            question_action = _QUESTION_ACTION_RE.fullmatch(path)
            if question_action:
                self._require_manager(user)
                ticket_id, action = question_action.groups()
                if action == "answer":
                    data = self._read_json()
                    answer = data.get("answer")
                    if not isinstance(answer, str):
                        raise ApiError(400, "缺少 answer")
                    ticket = self.app.questions.answer_ticket(ticket_id, answer, user)
                    self._send_json(200, {"ok": True, "ticket": ticket})
                    return
                self._read_json(optional=True)
                if action == "escalate":
                    ticket = self.app.questions.escalate_ticket(ticket_id, user)
                    self._send_json(200, {"ok": True, "ticket": ticket})
                    return
                if action == "publish":
                    result = self.app.publish_faq(ticket_id, user)
                    self._send_json(200, {"ok": True, **result})
                    return
            if path == "/api/reindex":
                self._require_manager(user)
                data = self._read_json(optional=True)
                force = bool(data.get("force", True))
                result = self.app.kb.reindex(force=force)
                self.app.boot_error = None
                self._send_json(200, {"result": result, "stats": self.app.kb.stats()})
                return
            if path == "/api/documents":
                self._require_manager(user)
                self._handle_upload(parsed.query)
                return
            raise ApiError(404, "接口不存在")
        except ApiError as exc:
            self._error_payload(exc.status, exc.message)
        except QuestionNotFoundError as exc:
            self._error_payload(404, str(exc))
        except QuestionPermissionError as exc:
            self._error_payload(403, str(exc))
        except QuestionStateError as exc:
            self._error_payload(409, str(exc))
        except UnsupportedFormatError as exc:
            self._error_payload(400, str(exc))
        except DocumentParseError as exc:
            self._error_payload(422, str(exc))
        except ProviderError as exc:
            self._error_payload(503, f"模型或向量服务不可用：{exc}")
        except KnowledgeBaseError as exc:
            self._error_payload(409, str(exc))
        except ValueError as exc:
            self._error_payload(400, str(exc))
        except Exception:
            self._error_payload(500, "服务器内部错误")

    def _stream_chat(
        self, question: str, session_id: str | None, user: dict[str, Any]
    ) -> None:
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-store")
            self.send_header("X-Accel-Buffering", "no")
            self.send_header("Connection", "close")
            self._security_headers()
            self.end_headers()
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
            self.close_connection = True
            return
        self.close_connection = True

        def emit(event: dict[str, Any]) -> None:
            self.wfile.write((json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8"))
            self.wfile.flush()

        try:
            result = self.app.agent.answer(
                question,
                session_id=session_id,
                persist=True,
                emit=emit,
                owner_id=user["id"],
            )
            result = self.app.record_web_answer(user, question, result)
            answer = str(result.get("answer", ""))
            for start in range(0, len(answer), 14):
                emit({"type": "token", "text": answer[start : start + 14]})
                if STREAM_DELAY_SECONDS:
                    time.sleep(STREAM_DELAY_SECONDS)
            emit({"type": "result", "data": result})
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
            return
        except Exception as exc:
            try:
                emit({"type": "error", "message": f"生成回答失败：{exc}"})
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
                return

    def _handle_upload(self, query_string: str) -> None:
        query = parse_qs(query_string)
        filename = (query.get("filename") or [""])[0]
        if not filename:
            raise ApiError(400, "缺少 filename 参数")
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            raise ApiError(400, "缺少 Content-Length")
        try:
            length = int(raw_length)
        except ValueError as exc:
            raise ApiError(400, "Content-Length 无效") from exc
        if length <= 0:
            raise ApiError(400, "不能上传空文件")
        limit = self.app.settings.max_upload_mb * 1024 * 1024
        if length > limit:
            self._body_consumed = True
            if length <= limit + 2 * 1024 * 1024:
                try:
                    self.rfile.read(length)
                except OSError:
                    pass
            else:
                self.close_connection = True
            raise ApiError(413, f"文件超过上传上限 {self.app.settings.max_upload_mb} MB")
        data = self.rfile.read(length)
        self._body_consumed = True
        if len(data) != length:
            raise ApiError(400, "上传数据不完整")
        saved = self.app.kb.add_bytes(filename, data)
        document = next(
            (
                item
                for item in self.app.kb.list_documents()
                if item.get("source") == saved["source"]
            ),
            None,
        )
        self._send_json(
            201,
            {
                "ok": True,
                "saved": saved,
                "document": document,
                "stats": self.app.kb.stats(),
            },
        )

    # ---------------------------------------------------------------- DELETE

    def do_DELETE(self) -> None:  # noqa: N802
        self._body_consumed = False
        parsed = urlsplit(self.path)
        path = unquote(parsed.path)
        try:
            user = self._require_user()
            if path.startswith("/api/sessions/"):
                session_id = path[len("/api/sessions/") :].strip("/")
                if not _SESSION_ID_RE.fullmatch(session_id):
                    raise ApiError(400, "会话 ID 无效")
                if not self.app.memory.delete_session(session_id, owner_id=user["id"]):
                    raise ApiError(404, "会话不存在")
                self._send_json(200, {"deleted": True, "id": session_id})
                return
            if path.startswith("/api/documents/"):
                self._require_manager(user)
                doc_id = path[len("/api/documents/") :].strip("/")
                if not doc_id or "/" in doc_id:
                    raise ApiError(400, "文档 ID 无效")
                try:
                    deleted = self.app.kb.delete_document(doc_id)
                except DocumentNotFoundError as exc:
                    raise ApiError(404, str(exc)) from exc
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "deleted": deleted["deleted"],
                        "stats": self.app.kb.stats(),
                    },
                )
                return
            raise ApiError(404, "接口不存在")
        except ApiError as exc:
            self._error_payload(exc.status, exc.message)
        except ProviderError as exc:
            self._error_payload(503, f"索引重建失败：{exc}")
        except KnowledgeBaseError as exc:
            self._error_payload(409, str(exc))
        except Exception:
            self._error_payload(500, "服务器内部错误")


class ArkHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        # Browsers and short-lived HTTP clients routinely close keep-alive
        # sockets without a graceful FIN.  Those are not request failures and
        # should not print a traceback for every closed tab.
        _, exc, _ = sys.exc_info()
        if isinstance(exc, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


def create_server(
    settings: Settings,
    *,
    host: str | None = None,
    port: int | None = None,
) -> ArkHTTPServer:
    app = Application(settings)
    server = ArkHTTPServer(
        (host or settings.host, settings.port if port is None else port),
        ArkRequestHandler,
    )
    server.app = app  # type: ignore[attr-defined]
    return server


def serve(settings: Settings, *, open_browser: bool = False) -> None:
    server = create_server(settings)
    app: Application = server.app  # type: ignore[attr-defined]
    address = server.server_address
    display_host = str(address[0])
    if display_host in {"0.0.0.0", "::"}:
        display_host = "127.0.0.1"
    url = f"http://{display_host}:{address[1]}"
    print(f"知源 Knowledge Ark v{__version__} 已启动：{url}")
    print(f"模式：{settings.llm_label} · 向量：{settings.embedding_label}")
    if settings.auth_enabled:
        print("登录：已启用本地账号（老板 / 经理 / 员工）；演示账号见登录页。")
    else:
        print("登录：未启用（本地信任模式）。")
    print("按 Ctrl+C 停止服务。数据仅保存在本机。")
    if app.boot_error:
        print(f"警告：知识库初始化未完成：{app.boot_error}", file=sys.stderr)
    if open_browser:
        timer = threading.Timer(0.5, lambda: webbrowser.open(url))
        timer.daemon = True
        timer.start()
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print("\n正在停止知源...")
    finally:
        server.server_close()
