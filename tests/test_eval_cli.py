from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from knowledge_ark.agent import KnowledgeAgent
from knowledge_ark.evaluation import evaluate, load_cases

from tests.helpers import ROOT, make_kb, workspace, write_docs

LEAVE = (
    "# 员工假期制度\n\n## 年假\n员工入职满一年后，每年享有 5 天年假。\n\n"
    "## 病假\n员工每年享有 10 天带薪病假。\n"
)
TRAVEL = "# 差旅制度\n\n## 住宿\n北京、上海、广州、深圳等一线城市住宿费上限为每晚 600 元。\n"


def cli_env(root: Path) -> dict[str, str]:
    env = os.environ.copy()
    for key in list(env):
        if key.startswith("KA_"):
            env.pop(key)
    env.update(
        {
            "KA_DATA_DIR": str(root / "data"),
            "KA_DOCS_DIR": str(root / "knowledge"),
            "PYTHONPATH": str(ROOT),
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
        }
    )
    return env


def run_cli(root: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "knowledge_ark", *args],
        cwd=root,
        env=cli_env(root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=40,
    )


class EvaluationTests(unittest.TestCase):
    def test_load_cases_and_metrics(self) -> None:
        with workspace("eval") as root:
            settings, kb = make_kb(root, {"leave.md": LEAVE, "travel.md": TRAVEL})
            cases_path = root / "cases.jsonl"
            cases_path.write_text(
                "\n".join(
                    [
                        "# comment",
                        "",
                        json.dumps(
                            {
                                "id": "ok",
                                "question": "员工入职满一年后，每年有几天年假？",
                                "expected_source": "leave.md",
                                "expected_terms": ["5 天"],
                            },
                            ensure_ascii=False,
                        ),
                        json.dumps(
                            {
                                "id": "refuse",
                                "question": "公司是否在火星设有研发中心？",
                                "expect_refusal": True,
                            },
                            ensure_ascii=False,
                        ),
                        json.dumps(
                            {
                                "id": "wrong-source",
                                "question": "员工入职满一年后，每年有几天年假？",
                                "expected_source": "travel.md",
                                "expected_terms": ["5 天"],
                            },
                            ensure_ascii=False,
                        ),
                    ]
                ),
                encoding="utf-8",
            )
            cases = load_cases(cases_path)
            self.assertEqual(len(cases), 3)
            report = evaluate(KnowledgeAgent(settings, kb), cases)
            metrics = report["metrics"]
            self.assertEqual(metrics["total"], 3)
            self.assertEqual(metrics["passed"], 2)
            self.assertAlmostEqual(metrics["answerable"], 2)
            self.assertAlmostEqual(metrics["refusal"], 1)
            self.assertEqual(metrics["retrieval_hit_rate"], 0.5)
            self.assertEqual(metrics["term_hit_rate"], 1.0)
            self.assertEqual(metrics["citation_rate"], 1.0)
            self.assertEqual(metrics["refusal_accuracy"], 1.0)
            by_id = {case["id"]: case for case in report["cases"]}
            self.assertTrue(by_id["ok"]["passed"])
            self.assertTrue(by_id["refuse"]["passed"])
            self.assertFalse(by_id["wrong-source"]["passed"])
            self.assertIn("期望来源", by_id["wrong-source"]["reason"])
            self.assertGreaterEqual(metrics["avg_latency_ms"], 0)

    def test_load_cases_errors(self) -> None:
        with workspace("eval-errors") as root:
            with self.assertRaises(FileNotFoundError):
                load_cases(root / "missing.jsonl")
            bad_json = root / "bad.jsonl"
            bad_json.write_text("{not json}\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_cases(bad_json)
            missing_id = root / "missing-id.jsonl"
            missing_id.write_text('{"question": "x"}\n', encoding="utf-8")
            with self.assertRaises(ValueError):
                load_cases(missing_id)
            empty = root / "empty.jsonl"
            empty.write_text("\n# only comment\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_cases(empty)


class CliTests(unittest.TestCase):
    def test_cli_end_to_end(self) -> None:
        with workspace("cli") as root:
            write_docs(root, {"leave.md": LEAVE, "travel.md": TRAVEL})
            cases_path = root / "cases.jsonl"
            cases_path.write_text(
                "\n".join(
                    [
                        json.dumps(
                            {
                                "id": "cli-1",
                                "question": "员工入职满一年后，每年有几天年假？",
                                "expected_source": "leave.md",
                                "expected_terms": ["5 天"],
                            },
                            ensure_ascii=False,
                        ),
                        json.dumps(
                            {
                                "id": "cli-2",
                                "question": "公司是否在火星设有研发中心？",
                                "expect_refusal": True,
                            },
                            ensure_ascii=False,
                        ),
                    ]
                ),
                encoding="utf-8",
            )

            result = run_cli(root, ["--version"])
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("1.0.0", result.stdout)

            result = run_cli(root, ["reindex", "--force"])
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("索引已更新", result.stdout)
            self.assertIn("2 份资料", result.stdout)

            result = run_cli(root, ["ask", "--json", "员工入职满一年后，每年有几天年假？"])
            self.assertEqual(result.returncode, 0, result.stderr)
            answer = json.loads(result.stdout)
            self.assertEqual(answer["route"], "rag")
            self.assertIn("5 天", answer["answer"])
            self.assertGreaterEqual(len(answer["citations"]), 1)

            first = run_cli(root, ["ask", "--json", "--session", "cli-study", "员工入职满一年后，每年有几天年假？"])
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertEqual(json.loads(first.stdout)["session_id"], "cli-study")
            follow = run_cli(root, ["ask", "--json", "--session", "cli-study", "那病假呢？"])
            self.assertEqual(follow.returncode, 0, follow.stderr)
            follow_payload = json.loads(follow.stdout)
            self.assertIn("10 天", follow_payload["answer"])
            self.assertIn("年假", follow_payload["resolved_query"])
            self.assertEqual(follow_payload["session_id"], "cli-study")

            result = run_cli(root, ["search", "--json", "年假"])
            self.assertEqual(result.returncode, 0, result.stderr)
            search_payload = json.loads(result.stdout)
            self.assertEqual(search_payload["hits"][0]["source"], "leave.md")

            result = run_cli(root, ["documents", "--json"])
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(json.loads(result.stdout)["documents"]), 2)

            result = run_cli(root, ["doctor", "--json"])
            self.assertEqual(result.returncode, 0, result.stderr)
            doctor = json.loads(result.stdout)
            self.assertEqual(doctor["version"], "1.0.0")
            self.assertTrue(doctor["index"]["ready"])
            self.assertEqual(doctor["llm_provider"], "extractive")

            report_path = root / "report.json"
            result = run_cli(
                root, ["eval", "--cases", str(cases_path), "--out", str(report_path), "--json"]
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report["metrics"]["passed"], 2)
            self.assertTrue(report_path.is_file())
            self.assertEqual(json.loads(report_path.read_text(encoding="utf-8"))["metrics"]["total"], 2)

            import_file = root / "imported.md"
            import_file.write_text("# 导入资料\n\n新增条目的编号为 7788。", encoding="utf-8")
            result = run_cli(root, ["add", str(import_file)])
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("uploads/imported.md", result.stdout)
            self.assertTrue((root / "knowledge" / "uploads" / "imported.md").is_file())
            result = run_cli(root, ["documents", "--json"])
            self.assertEqual(len(json.loads(result.stdout)["documents"]), 3)

            result = run_cli(root, ["eval", "--cases", str(root / "missing.jsonl")])
            self.assertEqual(result.returncode, 1)
            self.assertIn("错误", result.stderr)

    def test_help_lists_commands(self) -> None:
        with workspace("cli-help") as root:
            result = run_cli(root, ["--help"])
            self.assertEqual(result.returncode, 0, result.stderr)
            for command in ["reindex", "add", "ask", "search", "documents", "serve", "eval", "doctor"]:
                self.assertIn(command, result.stdout)


if __name__ == "__main__":
    unittest.main()
