from __future__ import annotations

import unittest

from knowledge_ark.text import (
    clean_document,
    compact_excerpt,
    is_followup_question,
    rewrite_followup,
    split_sentences,
    strip_question_filler,
    tokenize,
)
from knowledge_ark.tools import ToolError, format_number, safe_calculate


class TextTests(unittest.TestCase):
    def test_tokenize_mixed_text_uses_cjk_bigrams(self) -> None:
        tokens = tokenize("员工 annual leave 5 天")
        self.assertIn("员工", tokens)
        self.assertIn("天", tokens)
        self.assertIn("annual", tokens)
        self.assertIn("leave", tokens)
        self.assertIn("5", tokens)
        self.assertEqual(tokenize("the and of"), [])

    def test_focus_query_removes_interrogatives(self) -> None:
        self.assertEqual(strip_question_filler("员工年假有几天？"), "员工年假")
        self.assertEqual(strip_question_filler("What is the annual leave?"), "年假")
        self.assertEqual(strip_question_filler("那入职半年呢？"), "入职半年")

    def test_followup_detection_and_rewrite(self) -> None:
        self.assertTrue(is_followup_question("那病假呢？"))
        self.assertTrue(is_followup_question("那如果是 3 天呢"))
        self.assertFalse(is_followup_question("公司食堂几点开放？"))
        self.assertEqual(
            rewrite_followup("那病假呢？", "年假有几天？"),
            "年假有几天？ 那病假呢？",
        )
        self.assertEqual(rewrite_followup("病假几天？", None), "病假几天？")

    def test_split_sentences_joins_soft_wrapped_lines(self) -> None:
        wrapped = "出差期间因航班延误超过 4 小时产生\n的合理改签费，可凭证明报销。\n下一句。"
        units = split_sentences(wrapped)
        self.assertEqual(len(units), 2)
        self.assertIn("产生", units[0])
        self.assertIn("的合理改签费", units[0])
        self.assertTrue(units[0].endswith("。"))

    def test_split_sentences_keeps_bullets_and_table_rows(self) -> None:
        text = "- 第一条没有句号\n- 第二条没有句号\nA | B\nC | D"
        units = split_sentences(text)
        self.assertEqual(len(units), 4)
        self.assertNotIn("第一条没有句号第二条", units[0])

    def test_clean_document_and_excerpt(self) -> None:
        self.assertEqual(clean_document("a  \r\n\r\n\r\n\r\nb\u200b"), "a\n\nb")
        self.assertEqual(compact_excerpt("a\n\n  b", 20), "a b")
        self.assertTrue(compact_excerpt("x" * 50, 20).endswith("…"))


class CalculatorTests(unittest.TestCase):
    def test_arithmetic_and_functions(self) -> None:
        self.assertEqual(safe_calculate("(1280 * 0.85 + 60) / 2"), 574)
        self.assertEqual(safe_calculate("2^10"), 1024)
        self.assertEqual(safe_calculate("sqrt(16) + abs(-3)"), 7)
        self.assertEqual(safe_calculate("round(3.14159, 2)"), 3.14)
        self.assertEqual(format_number(5.0), "5")
        self.assertEqual(format_number(0.5), "0.5")

    def test_code_and_unsafe_inputs_are_rejected(self) -> None:
        for expression in [
            "__import__('os').system('echo hi')",
            "(1).__class__",
            "[1, 2, 3]",
            "9 ** 1000",
            "1 / 0",
            "",
            "a + 1",
            "x" * 300,
        ]:
            with self.subTest(expression=expression):
                with self.assertRaises(ToolError):
                    safe_calculate(expression)

    def test_boolean_and_complex_results_are_rejected(self) -> None:
        with self.assertRaises(ToolError):
            safe_calculate("True + 1")
        with self.assertRaises(ToolError):
            safe_calculate("sqrt(-1)")


if __name__ == "__main__":
    unittest.main()
