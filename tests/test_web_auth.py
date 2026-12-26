from __future__ import annotations

import unittest

from tests.helpers import workspace
from tests.test_web_api import http_request, parse_json, running_app

LEAVE = (
    "# 员工假期制度\n\n## 年假\n员工入职满一年后，每年享有 5 天年假。\n\n"
    "## 病假\n员工每年享有 10 天带薪病假。\n"
)


def login(base: str, username: str, password: str) -> tuple[str, dict]:
    status, headers, body = http_request(
        base,
        "POST",
        "/api/auth/login",
        json_body={"username": username, "password": password},
    )
    if status != 200:
        raise AssertionError(f"login failed: {status} {body!r}")
    cookie_header = headers.get("set-cookie", "")
    return cookie_header.split(";", 1)[0], parse_json(body)["user"]


class WebAuthTests(unittest.TestCase):
    def test_authentication_roles_cookies_and_logout(self) -> None:
        with workspace("web-auth") as root, running_app(
            root, {"leave.md": LEAVE}, auth_enabled=True
        ) as (base, _server, _settings):
            status, _headers, body = http_request(base, "GET", "/api/health")
            self.assertEqual(status, 200)
            self.assertTrue(parse_json(body)["auth_required"])

            for path in ("/api/bootstrap", "/api/stats", "/api/documents", "/api/sessions"):
                with self.subTest(path=path):
                    status, _headers, _body = http_request(base, "GET", path)
                    self.assertEqual(status, 401)

            status, _headers, body = http_request(base, "GET", "/api/auth/options")
            options = parse_json(body)
            self.assertEqual(status, 200)
            self.assertTrue(options["auth_required"])
            self.assertEqual(len(options["demo_accounts"]), 3)
            self.assertEqual(
                {account["username"] for account in options["demo_accounts"]},
                {"admin", "manager", "employee"},
            )
            self.assertTrue(all(account["password"] for account in options["demo_accounts"]))

            status, headers, body = http_request(
                base,
                "POST",
                "/api/auth/login",
                json_body={"username": "employee", "password": "wrong-password"},
            )
            self.assertEqual(status, 401)
            self.assertNotIn("set-cookie", headers)
            self.assertIn("不正确", parse_json(body)["error"])

            cookie, user = login(base, "employee", "employee123")
            self.assertEqual(user["role"], "employee")
            status, headers, _body = http_request(
                base,
                "POST",
                "/api/auth/login",
                json_body={"username": "employee", "password": "employee123"},
            )
            self.assertEqual(status, 200)
            self.assertIn("HttpOnly", headers["set-cookie"])
            self.assertIn("SameSite=Lax", headers["set-cookie"])
            self.assertIn("Path=/", headers["set-cookie"])

            status, _headers, body = http_request(
                base, "GET", "/api/bootstrap", headers={"Cookie": cookie}
            )
            employee_boot = parse_json(body)
            self.assertEqual(status, 200)
            self.assertEqual(employee_boot["user"]["role"], "employee")
            self.assertFalse(employee_boot["permissions"]["manage_documents"])
            self.assertTrue(employee_boot["permissions"]["view_documents"])
            self.assertEqual(employee_boot["sessions"], [])

            manager_cookie, manager = login(base, "manager", "manager123")
            self.assertEqual(manager["role_label"], "经理")
            status, _headers, body = http_request(
                base, "GET", "/api/bootstrap", headers={"Cookie": manager_cookie}
            )
            self.assertTrue(parse_json(body)["permissions"]["manage_documents"])

            admin_cookie, admin = login(base, "admin", "admin123")
            self.assertEqual(admin["role_label"], "老板")
            status, _headers, body = http_request(
                base, "GET", "/api/bootstrap", headers={"Cookie": admin_cookie}
            )
            self.assertTrue(parse_json(body)["permissions"]["manage_documents"])

            status, headers, _body = http_request(
                base, "POST", "/api/auth/logout", json_body={}, headers={"Cookie": cookie}
            )
            self.assertEqual(status, 200)
            self.assertIn("Max-Age=0", headers["set-cookie"])
            status, _headers, _body = http_request(
                base, "GET", "/api/bootstrap", headers={"Cookie": cookie}
            )
            self.assertEqual(status, 401)

    def test_employee_can_read_full_documents_but_cannot_manage(self) -> None:
        with workspace("web-employee") as root, running_app(
            root, {"leave.md": LEAVE}, auth_enabled=True
        ) as (base, _server, _settings):
            employee_cookie, _user = login(base, "employee", "employee123")
            headers = {"Cookie": employee_cookie}
            status, _headers, body = http_request(base, "GET", "/api/documents", headers=headers)
            documents = parse_json(body)["documents"]
            self.assertEqual(status, 200)
            self.assertEqual(len(documents), 1)
            doc_id = documents[0]["id"]

            status, _headers, body = http_request(
                base, "GET", f"/api/documents/{doc_id}", headers=headers
            )
            detail = parse_json(body)
            self.assertEqual(status, 200)
            self.assertEqual(detail["document"]["title"], "员工假期制度")
            self.assertEqual(len(detail["chunks"]), 2)
            self.assertIn("每年享有 5 天年假", "".join(chunk["text"] for chunk in detail["chunks"]))

            # Employee can chat (including normal conversation).
            status, _headers, body = http_request(
                base,
                "POST",
                "/api/chat",
                json_body={"question": "你好"},
                headers=headers,
            )
            self.assertEqual(status, 200)
            self.assertEqual(parse_json(body)["route"], "chat")

            # Server-side enforcement: hiding buttons in the UI is not the guard.
            status, _headers, body = http_request(
                base, "POST", "/api/reindex", json_body={"force": True}, headers=headers
            )
            self.assertEqual(status, 403)
            self.assertIn("仅老板或经理", parse_json(body)["error"])
            status, _headers, body = http_request(
                base,
                "POST",
                "/api/documents?filename=new.md",
                raw_body="# 新资料\n\n内容。".encode("utf-8"),
                headers=headers,
            )
            self.assertEqual(status, 403)
            status, _headers, body = http_request(
                base, "DELETE", f"/api/documents/{doc_id}", headers=headers
            )
            self.assertEqual(status, 403)
            self.assertTrue((root / "knowledge" / "leave.md").is_file())
            status, _headers, body = http_request(base, "GET", "/api/stats", headers=headers)
            self.assertEqual(parse_json(body)["documents"], 1)

            # The manager can do everything the employee cannot.
            manager_cookie, _manager = login(base, "manager", "manager123")
            manager_headers = {"Cookie": manager_cookie}
            status, _headers, body = http_request(
                base,
                "POST",
                "/api/documents?filename=remote.md",
                raw_body="# 远程办公\n\n每月最多 4 天远程办公。".encode("utf-8"),
                headers=manager_headers,
            )
            self.assertEqual(status, 201)
            new_doc = parse_json(body)["document"]
            self.assertEqual(new_doc["source"], "uploads/remote.md")
            status, _headers, body = http_request(
                base, "POST", "/api/reindex", json_body={"force": True}, headers=manager_headers
            )
            self.assertEqual(status, 200)
            self.assertTrue(parse_json(body)["result"]["changed"])
            status, _headers, body = http_request(
                base,
                "GET",
                f"/api/documents/{new_doc['id']}",
                headers={"Cookie": employee_cookie},
            )
            self.assertEqual(status, 200)
            self.assertIn("4 天", "".join(chunk["text"] for chunk in parse_json(body)["chunks"]))
            status, _headers, _body = http_request(
                base, "DELETE", f"/api/documents/{new_doc['id']}", headers=manager_headers
            )
            self.assertEqual(status, 200)
            self.assertFalse((root / "knowledge" / "uploads" / "remote.md").exists())

    def test_sessions_are_private_to_each_user(self) -> None:
        with workspace("web-session-owner") as root, running_app(
            root, {"leave.md": LEAVE}, auth_enabled=True
        ) as (base, _server, _settings):
            manager_cookie, _manager = login(base, "manager", "manager123")
            status, _headers, body = http_request(
                base,
                "POST",
                "/api/chat",
                json_body={"question": "你好"},
                headers={"Cookie": manager_cookie},
            )
            self.assertEqual(status, 200)
            manager_session = parse_json(body)["session_id"]
            self.assertTrue(manager_session)

            employee_cookie, _employee = login(base, "employee", "employee123")
            # Fresh employee has no sessions, and cannot read or continue the manager's.
            status, _headers, body = http_request(
                base, "GET", "/api/sessions", headers={"Cookie": employee_cookie}
            )
            self.assertEqual(parse_json(body)["sessions"], [])
            status, _headers, _body = http_request(
                base,
                "GET",
                f"/api/sessions/{manager_session}",
                headers={"Cookie": employee_cookie},
            )
            self.assertEqual(status, 404)
            status, _headers, _body = http_request(
                base,
                "POST",
                "/api/chat",
                json_body={"question": "你好", "session_id": manager_session},
                headers={"Cookie": employee_cookie},
            )
            self.assertEqual(status, 404)
            status, _headers, body = http_request(
                base,
                "POST",
                "/api/chat",
                json_body={"question": "你好"},
                headers={"Cookie": employee_cookie},
            )
            employee_session = parse_json(body)["session_id"]
            self.assertNotEqual(employee_session, manager_session)

            status, _headers, body = http_request(
                base, "GET", "/api/sessions", headers={"Cookie": manager_cookie}
            )
            manager_sessions = [item["id"] for item in parse_json(body)["sessions"]]
            self.assertEqual(manager_sessions, [manager_session])
            status, _headers, body = http_request(
                base, "GET", "/api/sessions", headers={"Cookie": employee_cookie}
            )
            self.assertEqual([item["id"] for item in parse_json(body)["sessions"]], [employee_session])
            # Manager also cannot read the employee's session.
            status, _headers, _body = http_request(
                base,
                "GET",
                f"/api/sessions/{employee_session}",
                headers={"Cookie": manager_cookie},
            )
            self.assertEqual(status, 404)

    def test_custom_demo_password_is_not_exposed_or_breaks_login(self) -> None:
        with workspace("web-auth-custom") as root, running_app(
            root,
            {"leave.md": LEAVE},
            auth_enabled=True,
            demo_admin_password="changed-admin-pass",
        ) as (base, _server, _settings):
            status, _headers, body = http_request(base, "GET", "/api/auth/options")
            accounts = parse_json(body)["demo_accounts"]
            self.assertTrue(all(account["password"] is None for account in accounts))
            status, _headers, _body = http_request(
                base,
                "POST",
                "/api/auth/login",
                json_body={"username": "admin", "password": "admin123"},
            )
            self.assertEqual(status, 401)
            _cookie, user = login(base, "admin", "changed-admin-pass")
            self.assertEqual(user["role"], "admin")


if __name__ == "__main__":
    unittest.main()
