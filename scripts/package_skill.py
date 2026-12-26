"""Build an installable Agent Skill archive without using Git or the network.

The archive contains the Skill entry point, runnable package, sample corpus,
tests, docs and helper scripts.  Local state (data/, sessions, .env, .venv,
.tmp/) is deliberately excluded so no private data is bundled.

Usage:
    python scripts/package_skill.py
    python scripts/package_skill.py --out dist/custom-name.zip
"""

from __future__ import annotations

import argparse
import hashlib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = "1.0.0"
SKILL_NAME = "enterprise-knowledge-agent"

INCLUDE_DIRS = ["knowledge_ark", "knowledge", "examples", "scripts", "docs", "tests"]
INCLUDE_FILES = [
    "SKILL.md",
    "README.md",
    "LICENSE",
    "pyproject.toml",
    "requirements-optional.txt",
    ".env.example",
    ".gitignore",
]
EXCLUDED_PARTS = {
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".git",
    ".venv",
    ".tmp",
    "data",
    "dist",
    # User-uploaded documents and FAQ entries generated from tickets are local
    # runtime content, not the bundled fictional demo corpus.
    "uploads",
}
EXCLUDED_SUFFIXES = {".pyc", ".pyo", ".tmp", ".log"}
EXCLUDED_NAMES = {"index.json", "memory.sqlite3", ".env"}


def _collect_files() -> list[Path]:
    files: list[Path] = []
    for name in INCLUDE_FILES:
        path = ROOT / name
        if not path.is_file():
            raise FileNotFoundError(f"packaging input is missing: {name}")
        files.append(path)
    for directory in INCLUDE_DIRS:
        root = ROOT / directory
        if not root.is_dir():
            raise FileNotFoundError(f"packaging directory is missing: {directory}")
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(ROOT)
            if any(part in EXCLUDED_PARTS for part in relative.parts):
                continue
            if path.suffix.lower() in EXCLUDED_SUFFIXES or path.name in EXCLUDED_NAMES:
                continue
            files.append(path)
    return sorted(set(files), key=lambda item: item.relative_to(ROOT).as_posix())


def build_archive(out: str | Path | None = None) -> dict[str, object]:
    target = Path(out) if out else ROOT / "dist" / f"knowledge-ark-skill-{VERSION}.zip"
    if not target.is_absolute():
        target = (ROOT / target).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    files = _collect_files()
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in files:
            relative = path.relative_to(ROOT).as_posix()
            info = zipfile.ZipInfo(f"{SKILL_NAME}/{relative}", date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            # Keep the shell launcher executable after extraction on Unix.
            info.external_attr = (0o755 if relative == "scripts/run.sh" else 0o644) << 16
            archive.writestr(info, path.read_bytes())
    data = target.read_bytes()
    return {
        "path": target,
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
        "files": len(files),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Package Knowledge Ark as an Agent Skill zip")
    parser.add_argument("--out", default=None, help="optional output zip path")
    args = parser.parse_args()
    result = build_archive(args.out)
    target: Path = result["path"]  # type: ignore[assignment]
    digest_path = target.with_name(target.name + ".sha256")
    digest_path.write_text(f"{result['sha256']}  {target.name}\n", encoding="utf-8")
    print(f"打包完成：{target}")
    print(f"文件数：{result['files']} · 大小：{result['bytes']} 字节")
    print(f"SHA-256：{result['sha256']}")
    print(f"校验文件：{digest_path}")
    print("提示：压缩包不含 data/、会话数据库、.env、.venv 或 .tmp。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
