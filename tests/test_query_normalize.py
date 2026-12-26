from __future__ import annotations

import unittest

from knowledge_ark.agent import KnowledgeAgent
from knowledge_ark.evaluation import evaluate, load_cases
from knowledge_ark.knowledge import KnowledgeBase
from knowledge_ark.query_normalize import normalize_numeric_units, normalize_query
from knowledge_ark.text import query_tokens, strip_question_filler

from tests.helpers import ROOT, make_settings, workspace


class QueryNormalizeTests(unittest.TestCase):
    def test_chinese_numerals_before_units_are_canonicalised(self) -> None:
        self.assertEqual(
            normalize_numeric_units("满一年，三十天，十二个月，三个工作日"),
            "满1年，30天，12个月，3个工作日",
        )
        # 一 inside ordinary words or before non-unit characters must stay.
        self.assertEqual(normalize_numeric_units("一线城市统一标准"), "一线城市统一标准")
        self.assertEqual(normalize_numeric_units("两个月"), "2个月")

    def test_colloquial_synonyms_become_searchable_terms(self) -> None:
        hotel = normalize_query("在北京出差住酒店，一晚最多能报多少钱？")
        self.assertIn("住宿", hotel)
        self.assertIn("每晚", hotel)
        self.assertIn("报销上限", hotel)
        self.assertNotIn("住酒店", hotel)

        procurement = normalize_query("公司买东西达到多少钱就要货比三家？")
        self.assertIn("采购", procurement)
        self.assertIn("比价", procurement)
        self.assertNotIn("买东西", procurement)

        security = normalize_query("发现口令外泄第一反应该做什么？")
        self.assertIn("密码泄露", security)
        self.assertNotIn("口令", security)
        self.assertNotIn("第一反应", security)

        leave = normalize_query("刚入职满一年的员工能休多少天带薪年休假？")
        self.assertIn("年假", leave)
        self.assertIn("1年", leave)

    def test_english_aliases_and_polite_lead_ins(self) -> None:
        self.assertEqual(strip_question_filler("What is the annual leave?"), "年假")
        self.assertEqual(strip_question_filler("谢谢你，那年假有几天？"), "年假")
        self.assertEqual(strip_question_filler("请问病假是带薪的吗？"), "带薪病假")
        self.assertIn("年假", query_tokens("带薪年休假有几天？"))

    def test_threshold_and_time_phrasings(self) -> None:
        self.assertIn("达到", normalize_query("采购金额达到多少元需要三家比价？"))
        self.assertNotIn("多少元", strip_question_filler("采购金额达到多少元需要三家比价？"))
        self.assertEqual(strip_question_filler("每季度的全员大会通常是什么时候开？"), "每季度的全员会")
        self.assertEqual(strip_question_filler("上班晚到会被扣钱吗？"), "迟到处理")


class ParaphraseRegressionTests(unittest.TestCase):
    def test_base_and_paraphrase_suites_pass(self) -> None:
        with workspace("paraphrase") as root:
            settings = make_settings(root, docs_dir=ROOT / "knowledge")
            kb = KnowledgeBase(settings)
            kb.reindex(force=True)
            agent = KnowledgeAgent(settings, kb)
            base = evaluate(agent, load_cases(ROOT / "examples" / "eval" / "cases.jsonl"))
            paraphrase = evaluate(
                agent, load_cases(ROOT / "examples" / "eval" / "paraphrase_cases.jsonl")
            )
            self.assertEqual(base["metrics"]["passed"], base["metrics"]["total"])
            self.assertEqual(base["metrics"]["total"], 23)
            self.assertEqual(paraphrase["metrics"]["passed"], paraphrase["metrics"]["total"])
            self.assertEqual(paraphrase["metrics"]["total"], 18)
            failed = [
                f"{case['id']}: {case['reason']}"
                for case in base["cases"] + paraphrase["cases"]
                if not case["passed"]
            ]
            self.assertEqual(failed, [])


if __name__ == "__main__":
    unittest.main()
