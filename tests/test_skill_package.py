from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import unittest
import zipfile

from scripts.package_skill import SKILL_NAME, build_archive

from tests.helpers import ROOT, workspace


class SkillAndPackagingTests(unittest.TestCase):
    def test_skill_entry_and_readme_contract(self) -> None:
        text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\n"))
        frontmatter, body = text[4:].split("\n---\n", 1)
        fields = {}
        for line in frontmatter.splitlines():
            if ":" in line:
                key, value = line.split(":", 1)
                fields[key.strip()] = value.strip()
        self.assertRegex(fields["name"], r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
        self.assertLessEqual(len(fields["name"]), 64)
        self.assertGreater(len(fields["description"]), 20)
        self.assertLessEqual(len(fields["description"]), 1024)
        self.assertIn("## 工作流", body)
        self.assertIn("## 输出约定", body)
        self.assertIn("citations", body)
        self.assertIn("route", body)
        self.assertIn("README.md", body)
        self.assertIn("docs/LEARNING_GUIDE.md", body)

        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for phrase in ["介绍", "特性", "快速开始", "使用方法", "输入输出示例", "项目结构", "测试与评测", "MIT"]:
            self.assertIn(phrase, readme)
        self.assertTrue((ROOT / "LICENSE").is_file())
        self.assertIn("MIT License", (ROOT / "LICENSE").read_text(encoding="utf-8"))
        self.assertTrue((ROOT / "docs" / "LEARNING_GUIDE.md").is_file())
        self.assertTrue((ROOT / "docs" / "ACCEPTANCE_REPORT.md").is_file())
        self.assertTrue((ROOT / "examples" / "eval" / "cases.jsonl").is_file())
        self.assertFalse((ROOT / ".git").exists(), "local development must not initialise Git")

    def test_archive_contains_skill_but_no_local_state_and_runs_extracted(self) -> None:
        with workspace("package") as root:
            target = root / "skill.zip"
            result = build_archive(target)
            self.assertEqual(result["path"], target.resolve())
            self.assertGreater(result["files"], 30)
            with zipfile.ZipFile(target) as archive:
                names = archive.namelist()
                self.assertIn(f"{SKILL_NAME}/SKILL.md", names)
                self.assertIn(f"{SKILL_NAME}/knowledge_ark/agent.py", names)
                self.assertIn(f"{SKILL_NAME}/knowledge_ark/web/static/app.js", names)
                self.assertIn(f"{SKILL_NAME}/README.md", names)
                self.assertIn(f"{SKILL_NAME}/LICENSE", names)
                self.assertTrue(any(name.endswith("02-leave-and-attendance.md") for name in names))
                for name in names:
                    self.assertFalse(name.startswith(f"{SKILL_NAME}/data/"), name)
                    for forbidden in ("/.venv/", "/.tmp/", "/.git/", "/__pycache__/"):
                        self.assertNotIn(forbidden, name)
                    self.assertFalse(name.endswith((".pyc", ".tmp", ".log")), name)
                    self.assertNotEqual(name.rsplit("/", 1)[-1], "memory.sqlite3")
                archive.extractall(root / "extracted")

            top = root / "extracted" / SKILL_NAME
            env = os.environ.copy()
            for key in list(env):
                if key.startswith("KA_"):
                    env.pop(key)
            env.update(
                {
                    "PYTHONPATH": str(top),
                    "KA_DATA_DIR": str(root / "zip-data"),
                    "KA_DOCS_DIR": str(top / "knowledge"),
                    "PYTHONUTF8": "1",
                    "PYTHONIOENCODING": "utf-8",
                }
            )
            reindex = subprocess.run(
                [sys.executable, "-m", "knowledge_ark", "reindex", "--force"],
                cwd=top,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=40,
            )
            self.assertEqual(reindex.returncode, 0, reindex.stderr)
            self.assertIn("12 份资料", reindex.stdout)
            ask = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "knowledge_ark",
                    "ask",
                    "--json",
                    "员工入职满一年后，每年有几天年假？",
                ],
                cwd=top,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=40,
            )
            self.assertEqual(ask.returncode, 0, ask.stderr)
            payload = json.loads(ask.stdout)
            self.assertEqual(payload["route"], "rag")
            self.assertIn("5 天", payload["answer"])
            self.assertGreaterEqual(len(payload["citations"]), 1)


if __name__ == "__main__":
    unittest.main()
