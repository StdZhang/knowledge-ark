from __future__ import annotations

import unittest

from knowledge_ark.questions import (
    QuestionPermissionError,
    QuestionStateError,
    QuestionStore,
    build_faq_document,
    classify_question,
    normalize_question_key,
)

from tests.helpers import workspace


EMPLOYEE = {"id": "usr_emp", "display_name": "小星", "role": "employee", "role_label": "员工"}
EMPLOYEE_TWO = {"id": "usr_emp2", "display_name": "小月", "role": "employee", "role_label": "员工"}
MANAGER = {"id": "usr_mgr", "display_name": "李经理", "role": "manager", "role_label": "经理"}
BOSS = {"id": "usr_boss", "display_name": "陈老板", "role": "admin", "role_label": "老板"}


class QuestionClassificationTests(unittest.TestCase):
    def test_categories_follow_the_document_domains(self) -> None:
        expected = {
            "年假有几天？": "leave",
            "出差住宿报销上限是多少？": "travel",
            "采购比价需要几家供应商？": "procurement",
            "密码外泄了怎么办？": "security",
            "新员工入职第一天要做什么？": "onboarding",
            "工资什么时候发？": "compensation",
            "A 级项目复盘在几天内完成？": "project",
            "办公用品每人每月额度多少？": "office",
            "公司有火星办公室吗？": "other",
        }
        for question, key in expected.items():
            with self.subTest(question=question):
                self.assertEqual(classify_question(question)["key"], key)
        self.assertEqual(classify_question("年假有几天？")["label"], "休假与考勤")

    def test_question_identity_is_stable_across_punctuation(self) -> None:
        self.assertEqual(
            normalize_question_key("年假有几天？"),
            normalize_question_key("年假有几天"),
        )
        self.assertEqual(
            normalize_question_key("公司的年假制度是什么？"),
            normalize_question_key("公司的年假制度是什么"),
        )
        self.assertNotEqual(
            normalize_question_key("年假有几天？"),
            normalize_question_key("病假有几天？"),
        )


class QuestionStoreTests(unittest.TestCase):
    def test_ticket_lifecycle_frequency_and_publication(self) -> None:
        with workspace("questions-store") as root:
            store = QuestionStore(root / "questions.sqlite3", hot_count=3, hot_askers=2)
            question = "公司允许带宠物上班吗？"
            first = store.record_question(question, EMPLOYEE, needs_ticket=True)
            self.assertEqual(first["outcome"], "ticket_created")
            ticket_id = first["ticket"]["id"]
            self.assertEqual(first["ticket"]["status"], "pending_manager")
            self.assertEqual(first["category"]["key"], "office")

            linked = store.record_question(question, EMPLOYEE, needs_ticket=True)
            self.assertEqual(linked["outcome"], "ticket_linked")
            self.assertEqual(linked["ticket"]["id"], ticket_id)
            self.assertEqual(linked["ticket"]["ask_count"], 2)
            self.assertEqual(linked["ticket"]["asker_count"], 1)

            from_second = store.record_question(question, EMPLOYEE_TWO, needs_ticket=True)
            self.assertEqual(from_second["ticket"]["id"], ticket_id)
            self.assertEqual(from_second["ticket"]["ask_count"], 3)
            self.assertEqual(from_second["ticket"]["asker_count"], 2)

            self_served = store.record_question("年假有几天？", EMPLOYEE, needs_ticket=False)
            self.assertEqual(self_served["outcome"], "self_served")
            self.assertIsNone(self_served["ticket"])

            mine = store.mine(EMPLOYEE["id"])
            self.assertEqual(mine["tickets"][0]["id"], ticket_id)
            self.assertEqual(mine["tickets"][0]["status"], "pending_manager")
            self.assertEqual(mine["tickets"][0]["asker_count"], 2)
            self.assertEqual(store.mine(EMPLOYEE_TWO["id"])["tickets"][0]["id"], ticket_id)
            self.assertEqual(store.mine("usr_other")["tickets"], [])

            manager_board = store.dashboard(MANAGER)
            self.assertEqual(manager_board["pending_tickets"][0]["id"], ticket_id)
            self.assertEqual(manager_board["summary"]["pending_manager"], 1)
            self.assertEqual(manager_board["hot_questions"][0]["count"], 3)
            self.assertEqual(manager_board["hot_questions"][0]["asker_count"], 2)
            self.assertFalse(manager_board["hot_questions"][0]["published"])
            self.assertEqual(manager_board["categories"][0]["events"] >= 1, True)
            self.assertTrue(any(event["outcome"] == "self_served" for event in manager_board["recent_events"]))

            with self.assertRaises(QuestionPermissionError):
                store.dashboard(EMPLOYEE)
            with self.assertRaises(QuestionPermissionError):
                store.answer_ticket(ticket_id, "不允许。", EMPLOYEE)

            answered = store.answer_ticket(ticket_id, "目前不允许带宠物上班，导盲犬等特殊情况请先联系行政部。", MANAGER)
            self.assertEqual(answered["status"], "answered")
            self.assertEqual(answered["answered_by_name"], "李经理")
            self.assertEqual(store.mine(EMPLOYEE_TWO["id"])["tickets"][0]["answer"], answered["answer"])
            with self.assertRaises(QuestionStateError):
                store.answer_ticket(ticket_id, "改一下。", BOSS)

            board = store.dashboard(MANAGER)
            self.assertEqual(board["pending_tickets"], [])
            self.assertEqual(board["answered_tickets"][0]["id"], ticket_id)
            self.assertEqual(board["answered_tickets"][0]["answer"], answered["answer"])
            self.assertIsNotNone(board["hot_questions"][0]["answer_ticket_id"])

            counts = store.counts_for_normalized(answered["normalized"])
            document = build_faq_document(answered, counts, BOSS)
            self.assertTrue(document["filename"].startswith("faq-office-"))
            self.assertIn("公司允许带宠物上班吗？", document["text"])
            self.assertIn("导盲犬", document["text"])
            self.assertIn("3 次", document["text"])
            self.assertIn("2 位同事", document["text"])

            published = store.mark_published(
                ticket_id,
                source="uploads/" + document["filename"],
                title=document["title"],
                actor=BOSS,
            )
            self.assertEqual(published["status"], "answered")
            self.assertEqual(published["published_source"], "uploads/" + document["filename"])
            with self.assertRaises(QuestionStateError):
                store.mark_published(ticket_id, source="uploads/x.md", title="x", actor=MANAGER)
            board = store.dashboard(BOSS)
            self.assertTrue(board["hot_questions"][0]["published"])
            self.assertIsNone(board["hot_questions"][0]["answer_ticket_id"])
            self.assertEqual(board["answered_tickets"][0]["published_source"], "uploads/" + document["filename"])

    def test_escalation_chain_and_role_limits(self) -> None:
        with workspace("questions-escalate") as root:
            store = QuestionStore(root / "questions.sqlite3")
            info = store.record_question("公司有火星办公室吗？", EMPLOYEE, needs_ticket=True)
            ticket_id = info["ticket"]["id"]
            with self.assertRaises(QuestionPermissionError):
                store.escalate_ticket(ticket_id, BOSS)
            with self.assertRaises(QuestionPermissionError):
                store.answer_ticket(ticket_id, "没有。", EMPLOYEE)

            escalated = store.escalate_ticket(ticket_id, MANAGER)
            self.assertEqual(escalated["status"], "pending_boss")
            self.assertEqual(escalated["escalated_by_name"], "李经理")
            with self.assertRaises(QuestionStateError):
                store.escalate_ticket(ticket_id, MANAGER)
            with self.assertRaises(QuestionPermissionError):
                store.answer_ticket(ticket_id, "没有。", MANAGER)
            manager_board = store.dashboard(MANAGER)
            self.assertEqual(manager_board["pending_tickets"], [])
            self.assertEqual(manager_board["summary"]["pending_boss"], 1)
            boss_board = store.dashboard(BOSS)
            self.assertEqual([item["id"] for item in boss_board["pending_tickets"]], [ticket_id])

            answered = store.answer_ticket(ticket_id, "目前没有火星办公室。", BOSS)
            self.assertEqual(answered["answered_by_name"], "陈老板")
            self.assertEqual(answered["answered_by_role"], "admin")
            self.assertEqual(store.mine(EMPLOYEE["id"])["tickets"][0]["status"], "answered")
            with self.assertRaises(QuestionPermissionError):
                store.mark_published(ticket_id, source="uploads/x.md", title="x", actor=EMPLOYEE)


if __name__ == "__main__":
    unittest.main()
