"""SQLite-backed conversation memory with a small, explicit schema."""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path
from typing import Any

from .models import utc_now_iso

_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class SessionAccessError(PermissionError):
    """Raised when a session belongs to a different local user."""


def _title_from_question(question: str) -> str:
    compact = re.sub(r"\s+", " ", question).strip() or "新对话"
    return compact if len(compact) <= 28 else compact[:28].rstrip() + "…"


class MemoryStore:
    """Persist sessions and messages locally; no data leaves the machine."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(str(self.db_path), timeout=10.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def _init_schema(self) -> None:
        with closing(self._connect()) as connection:
            with connection:
                connection.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS sessions (
                        id TEXT PRIMARY KEY,
                        title TEXT NOT NULL,
                        owner_id TEXT NOT NULL DEFAULT 'local',
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS messages (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        session_id TEXT NOT NULL
                            REFERENCES sessions(id) ON DELETE CASCADE,
                        role TEXT NOT NULL
                            CHECK(role IN ('user', 'assistant', 'system')),
                        content TEXT NOT NULL,
                        meta_json TEXT,
                        created_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_messages_session
                        ON messages(session_id, id);
                    """
                )
                columns = {
                    str(row["name"]) for row in connection.execute("PRAGMA table_info(sessions)")
                }
                if "owner_id" not in columns:
                    # v1 -> v2 migration: keep old local sessions under "local".
                    connection.execute(
                        "ALTER TABLE sessions ADD COLUMN owner_id TEXT NOT NULL DEFAULT 'local'"
                    )
                connection.execute(
                    "CREATE INDEX IF NOT EXISTS idx_sessions_owner "
                    "ON sessions(owner_id, updated_at DESC)"
                )

    @staticmethod
    def _new_id() -> str:
        return "ses_" + uuid.uuid4().hex[:12]

    def ensure_session(
        self, session_id: str | None, first_question: str, owner_id: str = "local"
    ) -> tuple[str, str]:
        """Return ``(session_id, title)``, creating the session when needed."""

        if session_id is not None and not _SESSION_ID_RE.fullmatch(session_id):
            raise ValueError("session_id 只能包含字母、数字、下划线和连字符，长度 1-64")
        owner_id = str(owner_id or "local")
        with closing(self._connect()) as connection:
            with connection:
                if session_id:
                    row = connection.execute(
                        "SELECT id, title, owner_id FROM sessions WHERE id = ?", (session_id,)
                    ).fetchone()
                    if row is not None:
                        if str(row["owner_id"]) != owner_id:
                            raise SessionAccessError("会话不存在或无权访问")
                        return str(row["id"]), str(row["title"])
                new_id = session_id or self._new_id()
                title = _title_from_question(first_question)
                now = utc_now_iso()
                connection.execute(
                    "INSERT INTO sessions(id, title, owner_id, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (new_id, title, owner_id, now, now),
                )
                return new_id, title

    def add_message(
        self,
        session_id: str,
        role: str,
        content: str,
        meta: dict[str, Any] | None = None,
    ) -> int:
        if role not in {"user", "assistant", "system"}:
            raise ValueError(f"未知的消息角色：{role}")
        meta_json = (
            json.dumps(meta, ensure_ascii=False, separators=(",", ":")) if meta is not None else None
        )
        now = utc_now_iso()
        with closing(self._connect()) as connection:
            with connection:
                cursor = connection.execute(
                    "INSERT INTO messages(session_id, role, content, meta_json, created_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (session_id, role, content, meta_json, now),
                )
                connection.execute(
                    "UPDATE sessions SET updated_at = ? WHERE id = ?", (now, session_id)
                )
                return int(cursor.lastrowid)

    def list_sessions(
        self, limit: int = 50, owner_id: str | None = None
    ) -> list[dict[str, Any]]:
        limit = max(1, min(200, int(limit)))
        with closing(self._connect()) as connection:
            where = "WHERE s.owner_id = ? " if owner_id is not None else ""
            parameters: list[Any] = [owner_id, limit] if owner_id is not None else [limit]
            rows = connection.execute(
                "SELECT s.id, s.title, s.created_at, s.updated_at, "
                "(SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id) AS message_count "
                "FROM sessions s " + where +
                "ORDER BY s.updated_at DESC, s.rowid DESC LIMIT ?",
                parameters,
            ).fetchall()
            return [
                {
                    "id": row["id"],
                    "title": row["title"],
                    "created_at": row["created_at"],
                    "updated_at": row["updated_at"],
                    "message_count": int(row["message_count"]),
                }
                for row in rows
            ]

    def get_session(
        self, session_id: str, owner_id: str | None = None
    ) -> dict[str, Any] | None:
        with closing(self._connect()) as connection:
            where = "WHERE id = ?"
            parameters: list[Any] = [session_id]
            if owner_id is not None:
                where += " AND owner_id = ?"
                parameters.append(owner_id)
            session = connection.execute(
                "SELECT id, title, created_at, updated_at FROM sessions " + where,
                parameters,
            ).fetchone()
            if session is None:
                return None
            rows = connection.execute(
                "SELECT id, role, content, meta_json, created_at FROM messages "
                "WHERE session_id = ? ORDER BY id ASC",
                (session_id,),
            ).fetchall()
            messages: list[dict[str, Any]] = []
            for row in rows:
                try:
                    meta = json.loads(row["meta_json"]) if row["meta_json"] else None
                except json.JSONDecodeError:
                    meta = None
                messages.append(
                    {
                        "id": int(row["id"]),
                        "role": row["role"],
                        "content": row["content"],
                        "meta": meta,
                        "created_at": row["created_at"],
                    }
                )
            return {
                "id": session["id"],
                "title": session["title"],
                "created_at": session["created_at"],
                "updated_at": session["updated_at"],
                "messages": messages,
            }

    def get_history(
        self, session_id: str, limit: int = 8, owner_id: str | None = None
    ) -> list[dict[str, str]]:
        """Return the most recent turns in chronological order."""

        limit = max(1, min(40, int(limit)))
        with closing(self._connect()) as connection:
            owner_filter = " AND s.owner_id = ?" if owner_id is not None else ""
            parameters: list[Any] = [session_id]
            if owner_id is not None:
                parameters.append(owner_id)
            parameters.append(limit)
            rows = connection.execute(
                "SELECT m.role, m.content FROM messages m JOIN sessions s ON s.id = m.session_id "
                "WHERE m.session_id = ? AND m.role IN ('user', 'assistant')"
                + owner_filter
                + " ORDER BY m.id DESC LIMIT ?",
                parameters,
            ).fetchall()
            return [{"role": row["role"], "content": row["content"]} for row in reversed(rows)]

    def last_user_question(
        self, session_id: str, owner_id: str | None = None
    ) -> str | None:
        with closing(self._connect()) as connection:
            owner_filter = " AND s.owner_id = ?" if owner_id is not None else ""
            parameters: list[Any] = [session_id]
            if owner_id is not None:
                parameters.append(owner_id)
            row = connection.execute(
                "SELECT m.content FROM messages m JOIN sessions s ON s.id = m.session_id "
                "WHERE m.session_id = ? AND m.role = 'user'" + owner_filter +
                " ORDER BY m.id DESC LIMIT 1",
                parameters,
            ).fetchone()
            return str(row["content"]) if row is not None else None

    def delete_session(self, session_id: str, owner_id: str | None = None) -> bool:
        with closing(self._connect()) as connection:
            with connection:
                if owner_id is None:
                    cursor = connection.execute(
                        "DELETE FROM sessions WHERE id = ?", (session_id,)
                    )
                else:
                    cursor = connection.execute(
                        "DELETE FROM sessions WHERE id = ? AND owner_id = ?",
                        (session_id, owner_id),
                    )
                return cursor.rowcount > 0

    def session_belongs_to(self, session_id: str, owner_id: str) -> bool:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT 1 FROM sessions WHERE id = ? AND owner_id = ?",
                (session_id, str(owner_id or "local")),
            ).fetchone()
            return row is not None

    def session_owner(self, session_id: str) -> str | None:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT owner_id FROM sessions WHERE id = ?", (session_id,)
            ).fetchone()
            return str(row["owner_id"]) if row is not None else None

    def update_last_assistant_meta(
        self, session_id: str, meta: dict[str, Any], owner_id: str | None = None
    ) -> bool:
        """Attach web-only metadata (question ticket/category) to the last reply."""

        meta_json = json.dumps(meta, ensure_ascii=False, separators=(",", ":"))
        with closing(self._connect()) as connection:
            with connection:
                if owner_id is not None:
                    row = connection.execute(
                        "SELECT m.id FROM messages m JOIN sessions s ON s.id = m.session_id "
                        "WHERE m.session_id = ? AND m.role = 'assistant' AND s.owner_id = ? "
                        "ORDER BY m.id DESC LIMIT 1",
                        (session_id, str(owner_id)),
                    ).fetchone()
                else:
                    row = connection.execute(
                        "SELECT id FROM messages WHERE session_id = ? AND role = 'assistant' "
                        "ORDER BY id DESC LIMIT 1",
                        (session_id,),
                    ).fetchone()
                if row is None:
                    return False
                cursor = connection.execute(
                    "UPDATE messages SET meta_json = ? WHERE id = ?",
                    (meta_json, int(row["id"])),
                )
                return cursor.rowcount > 0

    def session_count(self, owner_id: str | None = None) -> int:
        with closing(self._connect()) as connection:
            if owner_id is None:
                row = connection.execute("SELECT COUNT(*) AS count FROM sessions").fetchone()
            else:
                row = connection.execute(
                    "SELECT COUNT(*) AS count FROM sessions WHERE owner_id = ?", (owner_id,)
                ).fetchone()
            return int(row["count"]) if row is not None else 0
