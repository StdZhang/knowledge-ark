"""Local account, session and role helpers for the web application.

Passwords are stored as salted PBKDF2-HMAC-SHA256 hashes.  Session tokens are
random, HttpOnly cookies; only their SHA-256 hashes are persisted in SQLite.
This is a deliberately small local-demo auth layer, not an internet-facing IdP.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Any

from .config import Settings
from .models import utc_now_iso

ROLE_LABELS = {"admin": "老板", "manager": "经理", "employee": "员工"}
MANAGE_ROLES = frozenset({"admin", "manager"})
_USERNAME_RE = re.compile(r"^[a-z0-9_.-]{2,32}$")
_PBKDF2_ITERATIONS = 200_000


def can_manage_documents(role: str | None) -> bool:
    """Only the boss (admin) and manager can upload, delete or reindex."""

    return role in MANAGE_ROLES


def validate_username(username: str) -> str:
    username = str(username).strip().lower()
    if not _USERNAME_RE.fullmatch(username):
        raise ValueError("用户名需为 2-32 位小写字母、数字、下划线、点或连字符")
    return username


def hash_password(password: str, salt_hex: str | None = None) -> tuple[str, str]:
    if not isinstance(password, str) or not password:
        raise ValueError("密码不能为空")
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS
    ).hex()
    return digest, salt.hex()


def verify_password(password: str, salt_hex: str, expected_hash: str) -> bool:
    digest, _salt = hash_password(password, salt_hex)
    return hmac.compare_digest(digest, expected_hash)


def hash_session_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def public_user(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    value = dict(row)
    role = str(value.get("role", "employee"))
    display_name = str(value.get("display_name") or value.get("username") or "")
    return {
        "id": str(value.get("id", "")),
        "username": str(value.get("username", "")),
        "display_name": display_name,
        "role": role,
        "role_label": ROLE_LABELS.get(role, role),
        "can_manage_documents": can_manage_documents(role),
    }


class AuthStore:
    """SQLite-backed local users and login sessions."""

    def __init__(self, db_path: str | Path, settings: Settings) -> None:
        self.db_path = Path(db_path)
        self.settings = settings
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()
        self._seed_demo_users()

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
                    CREATE TABLE IF NOT EXISTS users (
                        id TEXT PRIMARY KEY,
                        username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                        display_name TEXT NOT NULL,
                        role TEXT NOT NULL CHECK(role IN ('admin', 'manager', 'employee')),
                        password_hash TEXT NOT NULL,
                        salt TEXT NOT NULL,
                        active INTEGER NOT NULL DEFAULT 1,
                        created_at TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS auth_sessions (
                        token_hash TEXT PRIMARY KEY,
                        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        created_at TEXT NOT NULL,
                        expires_at INTEGER NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_auth_sessions_user
                        ON auth_sessions(user_id);
                    """
                )

    def _seed_demo_users(self) -> None:
        if not self.settings.auth_seed_demo_users:
            return
        with closing(self._connect()) as connection:
            count = connection.execute("SELECT COUNT(*) AS count FROM users").fetchone()
            if count is not None and int(count["count"]) > 0:
                return
        for username, display_name, role, password in (
            ("admin", "陈老板", "admin", self.settings.demo_admin_password),
            ("manager", "李经理", "manager", self.settings.demo_manager_password),
            ("employee", "小星", "employee", self.settings.demo_employee_password),
        ):
            self.create_user(username, display_name, role, password)

    def create_user(self, username: str, display_name: str, role: str, password: str) -> dict[str, Any]:
        username = validate_username(username)
        if role not in ROLE_LABELS:
            raise ValueError(f"未知角色：{role}")
        if not str(display_name).strip():
            raise ValueError("显示名称不能为空")
        password_hash, salt = hash_password(password)
        user_id = "usr_" + secrets.token_hex(8)
        with closing(self._connect()) as connection:
            with connection:
                try:
                    connection.execute(
                        "INSERT INTO users(id, username, display_name, role, password_hash, salt, active, created_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, 1, ?)",
                        (user_id, username, str(display_name).strip()[:40], role, password_hash, salt, utc_now_iso()),
                    )
                except sqlite3.IntegrityError as exc:
                    raise ValueError(f"用户名已存在：{username}") from exc
        return {
            "id": user_id,
            "username": username,
            "display_name": str(display_name).strip()[:40],
            "role": role,
            "role_label": ROLE_LABELS[role],
            "can_manage_documents": can_manage_documents(role),
        }

    def get_user(self, user_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT id, username, display_name, role, active FROM users WHERE id = ? AND active = 1",
                (user_id,),
            ).fetchone()
            return public_user(row) if row is not None else None

    def list_users(self) -> list[dict[str, Any]]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT id, username, display_name, role, active FROM users ORDER BY username"
            ).fetchall()
            return [public_user(row) for row in rows]

    def authenticate(self, username: str, password: str) -> dict[str, Any] | None:
        username = str(username).strip().lower()
        if not username or not password:
            return None
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT id, username, display_name, role, password_hash, salt, active "
                "FROM users WHERE username = ? COLLATE NOCASE AND active = 1",
                (username,),
            ).fetchone()
        if row is None:
            return None
        if not verify_password(password, str(row["salt"]), str(row["password_hash"])):
            return None
        return public_user(row)

    def create_session(self, user_id: str, hours: int | None = None) -> str:
        hours = int(hours or self.settings.auth_session_hours)
        now = int(time.time())
        token = secrets.token_urlsafe(32)
        with closing(self._connect()) as connection:
            with connection:
                connection.execute("DELETE FROM auth_sessions WHERE expires_at <= ?", (now,))
                connection.execute(
                    "INSERT INTO auth_sessions(token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                    (hash_session_token(token), user_id, utc_now_iso(), now + hours * 3600),
                )
        return token

    def user_for_token(self, token: str | None) -> dict[str, Any] | None:
        if not token:
            return None
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT u.id, u.username, u.display_name, u.role, u.active "
                "FROM auth_sessions s JOIN users u ON u.id = s.user_id "
                "WHERE s.token_hash = ? AND s.expires_at > ? AND u.active = 1",
                (hash_session_token(token), int(time.time())),
            ).fetchone()
            return public_user(row) if row is not None else None

    def revoke_session(self, token: str | None) -> None:
        if not token:
            return
        with closing(self._connect()) as connection:
            with connection:
                connection.execute(
                    "DELETE FROM auth_sessions WHERE token_hash = ?",
                    (hash_session_token(token),),
                )

    def revoke_all_sessions(self, user_id: str) -> None:
        with closing(self._connect()) as connection:
            with connection:
                connection.execute("DELETE FROM auth_sessions WHERE user_id = ?", (user_id,))

    def session_count(self) -> int:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS count FROM auth_sessions WHERE expires_at > ?", (int(time.time()),)
            ).fetchone()
            return int(row["count"]) if row is not None else 0
