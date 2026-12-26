from __future__ import annotations

import unittest

from tests.helpers import workspace
from tests.test_web_api import http_request, parse_json, running_app
from tests.test_web_auth import login

LEAVE = (
    "# 员工假期制度\n\n## 年假\n员工入职满一年后，每年享有 5 天年假。\n\n"
    "## 病假\n员工每年享有 10 天带薪病假。\n"
)
OFFICE = "# 行政制度\n\n## 办公用品\n每人每月可领 200 元办公用品。\n"


def _json(status: int, body: bytes, expected: int) -> dict:
    if status != expected:
        raise AssertionError(f"expected HTTP {expected}, got {status}: {body!r}")
    return parse_json(body)


class WebQuestionFlowTests(unittest.TestCase):
    def test_question_to_manager_to_boss_then_publish_faq(self) -> None:
        question = "公司允许带宠物上班吗？"
        with workspace("web-questions") as root, running_app(
            root, {"leave.md": LEAVE, "office.md": OFFICE}, auth_enabled=True
        ) as (base, server, _settings):
            employee_cookie, _employee = login(base, "employee", "employee123")
            employee_headers = {"Cookie": employee_cookie}

            # An answered internal question is collected without opening a ticket.
            status, _headers, body = http_request(
                base, "POST", "/api/chat", json_body={"question": "年假有几天？"}, headers=employee_headers
            )
            answered = _json(status, body, 200)
            self.assertEqual(answered["route"], "rag")
            self.assertNotIn("question_ticket", answered)
            self.assertEqual(answered["question_category"]["key"], "leave")

            # First unanswered occurrence opens a ticket for the manager.
            status, _headers, body = http_request(
                base, "POST", "/api/chat", json_body={"question": question}, headers=employee_headers
            )
            first = _json(status, body, 200)
            self.assertEqual(first["route"], "insufficient")
            ticket = first["question_ticket"]
            ticket_id = ticket["id"]
            self.assertEqual(ticket["status"], "pending_manager")
            self.assertEqual(ticket["ask_count"], 1)
            self.assertEqual(ticket["asker_count"], 1)
            self.assertEqual(ticket["category_key"], "office")
            status, _headers, body = http_request(
                base, "GET", f"/api/sessions/{first['session_id']}", headers=employee_headers
            )
            session = _json(status, body, 200)
            saved_meta = session["messages"][-1]["meta"]
            self.assertEqual(saved_meta["question_ticket"]["id"], ticket_id)
            self.assertEqual(saved_meta["question_category"]["key"], "office")

            # A second employee asking the same question links to the existing open
            # ticket instead of creating a duplicate.
            server.app.auth.create_user("employee2", "小月", "employee", "employee234")
            second_cookie, _second = login(base, "employee2", "employee234")
            second_headers = {"Cookie": second_cookie}
            status, _headers, body = http_request(
                base, "POST", "/api/chat", json_body={"question": question}, headers=second_headers
            )
            second = _json(status, body, 200)
            self.assertEqual(second["question_ticket"]["id"], ticket_id)
            self.assertEqual(second["question_ticket"]["ask_count"], 2)
            self.assertEqual(second["question_ticket"]["asker_count"], 2)
            # Threshold is 3 asks and 2 askers; a third ask makes it a hot question.
            status, _headers, body = http_request(
                base, "POST", "/api/chat", json_body={"question": question}, headers=employee_headers
            )
            third = _json(status, body, 200)
            self.assertEqual(third["question_ticket"]["id"], ticket_id)
            self.assertEqual(third["question_ticket"]["ask_count"], 3)

            manager_cookie, _manager = login(base, "manager", "manager123")
            manager_headers = {"Cookie": manager_cookie}
            # Manager questions are not employees' questions and do not create tickets.
            status, _headers, body = http_request(
                base,
                "POST",
                "/api/chat",
                json_body={"question": "公司是否在火星设有研发中心？"},
                headers=manager_headers,
            )
            manager_ask = _json(status, body, 200)
            self.assertNotIn("question_ticket", manager_ask)

            # Employees can see their own tickets but cannot access the board or manage.
            status, _headers, body = http_request(
                base, "GET", "/api/questions/mine", headers=employee_headers
            )
            mine = _json(status, body, 200)
            self.assertEqual(mine["tickets"][0]["id"], ticket_id)
            self.assertEqual(mine["tickets"][0]["question"], question)
            self.assertEqual(mine["tickets"][0]["answer"], "")
            status, _headers, _body = http_request(
                base, "GET", "/api/questions/dashboard", headers=employee_headers
            )
            self.assertEqual(status, 403)
            status, _headers, _body = http_request(
                base,
                "POST",
                f"/api/questions/{ticket_id}/answer",
                json_body={"answer": "不允许。"},
                headers=employee_headers,
            )
            self.assertEqual(status, 403)

            # Manager sees pending ticket and hot group.
            status, _headers, body = http_request(
                base, "GET", "/api/questions/dashboard", headers=manager_headers
            )
            board = _json(status, body, 200)
            self.assertEqual([item["id"] for item in board["pending_tickets"]], [ticket_id])
            self.assertEqual(board["summary"]["pending_manager"], 1)
            hot = board["hot_questions"][0]
            self.assertEqual(hot["count"], 3)
            self.assertEqual(hot["asker_count"], 2)
            self.assertFalse(hot["published"])
            self.assertIsNone(hot["answer_ticket_id"])
            self.assertTrue(any(item["key"] == "office" for item in board["categories"]))
            self.assertTrue(any(item["question"] == question for item in board["recent_events"]))

            # Publishing before answering is rejected; answering works.
            status, _headers, body = http_request(
                base,
                "POST",
                f"/api/questions/{ticket_id}/publish",
                json_body={},
                headers=manager_headers,
            )
            self.assertEqual(status, 409)
            answer_text = "目前不允许带宠物上班，导盲犬等特殊情况请先联系行政部。"
            status, _headers, body = http_request(
                base,
                "POST",
                f"/api/questions/{ticket_id}/answer",
                json_body={"answer": answer_text},
                headers=manager_headers,
            )
            answered_ticket = _json(status, body, 200)["ticket"]
            self.assertEqual(answered_ticket["status"], "answered")
            self.assertEqual(answered_ticket["answered_by_name"], "李经理")

            status, _headers, body = http_request(
                base, "GET", "/api/questions/mine", headers=employee_headers
            )
            mine = _json(status, body, 200)
            self.assertEqual(mine["tickets"][0]["answer"], answer_text)

            status, _headers, body = http_request(
                base, "GET", "/api/questions/dashboard", headers=manager_headers
            )
            board = _json(status, body, 200)
            self.assertEqual(board["pending_tickets"], [])
            self.assertEqual(board["answered_tickets"][0]["id"], ticket_id)
            hot = board["hot_questions"][0]
            self.assertEqual(hot["answer_ticket_id"], ticket_id)
            self.assertEqual(hot["answer_preview"], answer_text)

            # Publish the answered ticket into the office FAQ document.
            status, _headers, body = http_request(
                base,
                "POST",
                f"/api/questions/{ticket_id}/publish",
                json_body={},
                headers=manager_headers,
            )
            published = _json(status, body, 200)
            self.assertTrue(published["published"])
            self.assertTrue(published["source"].startswith("uploads/faq-office-"))
            self.assertTrue((root / "knowledge" / published["source"]).is_file())
            status, _headers, body = http_request(
                base, "GET", "/api/documents", headers=manager_headers
            )
            documents = _json(status, body, 200)["documents"]
            self.assertEqual(len(documents), 3)
            faq = next(item for item in documents if item["source"] == published["source"])
            self.assertIn("常见问题", faq["title"])

            status, _headers, body = http_request(
                base, "GET", "/api/questions/dashboard", headers=manager_headers
            )
            board = _json(status, body, 200)
            self.assertTrue(board["hot_questions"][0]["published"])
            self.assertIsNone(board["hot_questions"][0]["answer_ticket_id"])
            self.assertEqual(board["answered_tickets"][0]["published_source"], published["source"])

            # After publication the same question is answerable from the FAQ with a citation.
            status, _headers, body = http_request(
                base,
                "POST",
                "/api/chat",
                json_body={"question": question},
                headers=employee_headers,
            )
            after = _json(status, body, 200)
            self.assertEqual(after["route"], "rag")
            self.assertIn("导盲犬", after["answer"])
            self.assertGreaterEqual(len(after["citations"]), 1)
            self.assertNotIn("question_ticket", after)

    def test_manager_escalation_then_boss_answers(self) -> None:
        question = "公司有火星办公室吗？"
        with workspace("web-questions-escalate") as root, running_app(
            root, {"leave.md": LEAVE, "office.md": OFFICE}, auth_enabled=True
        ) as (base, _server, _settings):
            employee_cookie, _employee = login(base, "employee", "employee123")
            employee_headers = {"Cookie": employee_cookie}
            status, _headers, body = http_request(
                base, "POST", "/api/chat", json_body={"question": question}, headers=employee_headers
            )
            ticket_id = _json(status, body, 200)["question_ticket"]["id"]

            manager_cookie, _manager = login(base, "manager", "manager123")
            manager_headers = {"Cookie": manager_cookie}
            status, _headers, body = http_request(
                base,
                "POST",
                f"/api/questions/{ticket_id}/escalate",
                json_body={},
                headers=manager_headers,
            )
            escalated = _json(status, body, 200)["ticket"]
            self.assertEqual(escalated["status"], "pending_boss")
            self.assertEqual(escalated["escalated_by_name"], "李经理")

            # Manager cannot answer an escalated ticket; boss can.
            status, _headers, _body = http_request(
                base,
                "POST",
                f"/api/questions/{ticket_id}/answer",
                json_body={"answer": "我试试。"},
                headers=manager_headers,
            )
            self.assertEqual(status, 403)
            boss_cookie, _boss = login(base, "admin", "admin123")
            boss_headers = {"Cookie": boss_cookie}
            status, _headers, body = http_request(
                base, "GET", "/api/questions/dashboard", headers=boss_headers
            )
            board = _json(status, body, 200)
            self.assertIn(ticket_id, [item["id"] for item in board["pending_tickets"]])
            status, _headers, body = http_request(
                base,
                "POST",
                f"/api/questions/{ticket_id}/answer",
                json_body={"answer": "目前没有火星办公室。"},
                headers=boss_headers,
            )
            answered = _json(status, body, 200)["ticket"]
            self.assertEqual(answered["status"], "answered")
            self.assertEqual(answered["answered_by_role"], "admin")
            self.assertEqual(answered["answered_by_name"], "陈老板")

            status, _headers, body = http_request(
                base, "GET", "/api/questions/mine", headers=employee_headers
            )
            mine = _json(status, body, 200)
            self.assertEqual(mine["tickets"][0]["status"], "answered")
            self.assertEqual(mine["tickets"][0]["answer"], "目前没有火星办公室。")


if __name__ == "__main__":
    unittest.main()
