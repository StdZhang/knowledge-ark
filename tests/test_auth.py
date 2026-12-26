from __future__ import annotations

import sqlite3
import unittest

from knowledge_ark.auth import AuthStore, can_manage_documents, hash_password, verify_password

from tests.helpers import make_settings, workspace


class AuthTests(unittest.TestCase):
    def test_seed_users_password_hashing_and_roles(self) -> None:
        with workspace("auth") as root:
            settings = make_settings(root, auth_enabled=True)
            store = AuthStore(settings.auth_db, settings)
            users = store.list_users()
            self.assertEqual([user["username"] for user in users], ["admin", "employee", "manager"])
            by_name = {user["username"]: user for user in users}
            self.assertEqual(by_name["admin"]["role_label"], "老板")
            self.assertEqual(by_name["manager"]["role_label"], "经理")
            self.assertEqual(by_name["employee"]["role_label"], "员工")
            self.assertTrue(can_manage_documents("admin"))
            self.assertTrue(can_manage_documents("manager"))
            self.assertFalse(can_manage_documents("employee"))

            self.assertEqual(store.authenticate("admin", "admin123")["role"], "admin")
            self.assertEqual(store.authenticate("MANAGER", "manager123")["role"], "manager")
            self.assertEqual(store.authenticate("employee", "employee123")["role"], "employee")
            self.assertIsNone(store.authenticate("employee", "wrong"))
            self.assertIsNone(store.authenticate("nobody", "employee123"))

            connection = sqlite3.connect(settings.auth_db)
            rows = connection.execute("SELECT username, password_hash, salt FROM users").fetchall()
            connection.close()
            for username, password_hash, salt in rows:
                self.assertNotIn(password_hash, {"admin123", "manager123", "employee123"})
                self.assertEqual(len(password_hash), 64)
                self.assertGreaterEqual(len(salt), 32)
                self.assertNotEqual(username + "123", password_hash)

            first, salt_one = hash_password("same-password")
            second, salt_two = hash_password("same-password")
            self.assertNotEqual(first, second)
            self.assertNotEqual(salt_one, salt_two)
            self.assertTrue(verify_password("same-password", salt_one, first))
            self.assertFalse(verify_password("other-password", salt_one, first))

    def test_login_sessions_tokens_and_revocation(self) -> None:
        with workspace("auth-session") as root:
            settings = make_settings(root, auth_enabled=True, auth_session_hours=2)
            store = AuthStore(settings.auth_db, settings)
            user = store.authenticate("employee", "employee123")
            token = store.create_session(user["id"])
            self.assertNotIn(token, settings.auth_db.read_text(encoding="utf-8", errors="ignore"))
            connection = sqlite3.connect(settings.auth_db)
            stored = connection.execute(
                "SELECT token_hash FROM auth_sessions WHERE token_hash = ?", (token,)
            ).fetchone()
            connection.close()
            self.assertIsNone(stored)
            self.assertEqual(store.session_count(), 1)
            current = store.user_for_token(token)
            self.assertEqual(current["username"], "employee")
            self.assertIsNone(store.user_for_token("not-a-real-token"))
            store.revoke_session(token)
            self.assertIsNone(store.user_for_token(token))
            self.assertEqual(store.session_count(), 0)

            token_two = store.create_session(user["id"])
            self.assertIsNotNone(store.user_for_token(token_two))
            store.revoke_all_sessions(user["id"])
            self.assertIsNone(store.user_for_token(token_two))

    def test_user_creation_validation_and_seed_switch(self) -> None:
        with workspace("auth-create") as root:
            settings = make_settings(root, auth_enabled=True, auth_seed_demo_users=False)
            store = AuthStore(settings.auth_db, settings)
            self.assertEqual(store.list_users(), [])
            created = store.create_user("alice.w", "Alice", "employee", "strong-pass")
            self.assertEqual(created["role_label"], "员工")
            self.assertFalse(created["can_manage_documents"])
            self.assertEqual(store.authenticate("alice.w", "strong-pass")["id"], created["id"])
            with self.assertRaises(ValueError):
                store.create_user("alice.w", "Alice 2", "employee", "strong-pass")
            with self.assertRaises(ValueError):
                store.create_user("bad name!", "Bad", "employee", "strong-pass")
            with self.assertRaises(ValueError):
                store.create_user("bob", "Bob", "owner", "strong-pass")
            with self.assertRaises(ValueError):
                hash_password("")

    def test_existing_users_are_not_seeded_again(self) -> None:
        with workspace("auth-reseed") as root:
            settings = make_settings(root, auth_enabled=True)
            first = AuthStore(settings.auth_db, settings)
            token = first.create_session(first.authenticate("admin", "admin123")["id"])
            second = AuthStore(settings.auth_db, settings)
            self.assertEqual(len(second.list_users()), 3)
            self.assertIsNotNone(second.user_for_token(token))


if __name__ == "__main__":
    unittest.main()
