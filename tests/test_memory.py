from __future__ import annotations

import sqlite3
import unittest

from knowledge_ark.memory import MemoryStore, SessionAccessError

from tests.helpers import workspace


class MemoryTests(unittest.TestCase):
    def test_session_message_and_persistence(self) -> None:
        with workspace("memory") as root:
            store = MemoryStore(root / "data" / "memory.sqlite3")
            self.assertEqual(store.session_count(), 0)
            session_id, title = store.ensure_session(None, "员工入职满一年后有几天年假？")
            self.assertTrue(session_id.startswith("ses_"))
            self.assertEqual(title, "员工入职满一年后有几天年假？")
            self.assertEqual(store.ensure_session(session_id, "ignored"), (session_id, title))
            store.add_message(session_id, "user", "问题")
            store.add_message(
                session_id,
                "assistant",
                "回答",
                meta={"route": "rag", "citations": [{"ref": 1}]},
            )
            self.assertEqual(store.last_user_question(session_id), "问题")
            self.assertEqual(
                store.get_history(session_id),
                [{"role": "user", "content": "问题"}, {"role": "assistant", "content": "回答"}],
            )
            reopened = MemoryStore(root / "data" / "memory.sqlite3")
            session = reopened.get_session(session_id)
            self.assertIsNotNone(session)
            self.assertEqual(len(session["messages"]), 2)
            self.assertEqual(session["messages"][1]["meta"]["route"], "rag")
            self.assertEqual(reopened.list_sessions()[0]["message_count"], 2)

    def test_order_limits_delete_and_title_truncation(self) -> None:
        with workspace("memory") as root:
            store = MemoryStore(root / "memory.sqlite3")
            first, _ = store.ensure_session("alpha", "a" * 80)
            store.add_message(first, "user", "hello")
            second, title = store.ensure_session("beta", "第二个会话")
            store.add_message(second, "user", "world")
            store.add_message(second, "assistant", "answer")
            sessions = store.list_sessions()
            self.assertEqual(sessions[0]["id"], "beta")
            self.assertEqual(len(store.get_session("alpha")["title"]), 29)
            self.assertEqual(title, "第二个会话")
            self.assertEqual(len(store.get_history(second, limit=1)), 1)
            self.assertEqual(store.get_history(second, limit=1)[0]["role"], "assistant")
            self.assertTrue(store.delete_session("beta"))
            self.assertFalse(store.delete_session("beta"))
            self.assertIsNone(store.get_session("beta"))
            self.assertEqual(store.session_count(), 1)

    def test_invalid_inputs(self) -> None:
        with workspace("memory") as root:
            store = MemoryStore(root / "memory.sqlite3")
            with self.assertRaises(ValueError):
                store.ensure_session("bad id!", "x")
            session, _ = store.ensure_session("ok-id_1", "x")
            with self.assertRaises(ValueError):
                store.add_message(session, "invalid", "x")

    def test_sessions_are_scoped_to_owner(self) -> None:
        with workspace("memory-owner") as root:
            store = MemoryStore(root / "memory.sqlite3")
            alice, _ = store.ensure_session(None, "Alice 的问题", owner_id="usr_alice")
            bob, _ = store.ensure_session(None, "Bob 的问题", owner_id="usr_bob")
            store.add_message(alice, "user", "Alice 的问题")
            store.add_message(bob, "user", "Bob 的问题")
            self.assertTrue(store.session_belongs_to(alice, "usr_alice"))
            self.assertFalse(store.session_belongs_to(alice, "usr_bob"))
            self.assertEqual(store.session_owner(alice), "usr_alice")
            self.assertEqual([item["id"] for item in store.list_sessions(owner_id="usr_alice")], [alice])
            self.assertEqual([item["id"] for item in store.list_sessions(owner_id="usr_bob")], [bob])
            self.assertIsNone(store.get_session(alice, owner_id="usr_bob"))
            self.assertEqual(store.get_history(alice, owner_id="usr_bob"), [])
            self.assertIsNone(store.last_user_question(alice, owner_id="usr_bob"))
            self.assertFalse(store.delete_session(alice, owner_id="usr_bob"))
            with self.assertRaises(SessionAccessError):
                store.ensure_session(alice, "冒用别人的会话", owner_id="usr_bob")
            self.assertTrue(store.get_session(alice, owner_id="usr_alice")["messages"])
            self.assertTrue(store.delete_session(alice, owner_id="usr_alice"))
            self.assertEqual(store.session_count(owner_id="usr_alice"), 0)
            self.assertEqual(store.session_count(owner_id="usr_bob"), 1)

    def test_v1_database_is_migrated_to_owner_scope(self) -> None:
        with workspace("memory-migration") as root:
            db_path = root / "data" / "memory.sqlite3"
            db_path.parent.mkdir(parents=True)
            connection = sqlite3.connect(db_path)
            connection.executescript(
                """
                CREATE TABLE sessions (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                    role TEXT NOT NULL CHECK(role IN ('user', 'assistant', 'system')),
                    content TEXT NOT NULL,
                    meta_json TEXT,
                    created_at TEXT NOT NULL
                );
                INSERT INTO sessions VALUES ('ses_old', '旧会话', '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00');
                INSERT INTO messages(session_id, role, content, meta_json, created_at)
                    VALUES ('ses_old', 'user', '旧问题', NULL, '2026-01-01T00:00:00+00:00');
                """
            )
            connection.commit()
            connection.close()
            store = MemoryStore(db_path)
            self.assertEqual(store.session_owner("ses_old"), "local")
            self.assertEqual(store.list_sessions(owner_id="local")[0]["id"], "ses_old")
            self.assertEqual(store.get_history("ses_old", owner_id="local")[0]["content"], "旧问题")
            store.add_message("ses_old", "assistant", "新回答")
            self.assertEqual(len(store.get_session("ses_old", owner_id="local")["messages"]), 2)


if __name__ == "__main__":
    unittest.main()
