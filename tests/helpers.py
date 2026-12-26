"""Shared test helpers: workspace-local temporary directories and file builders."""

from __future__ import annotations

import contextlib
import html
import io
import json
import shutil
import uuid
import zipfile
from pathlib import Path
from typing import Any, Iterator

from knowledge_ark.config import Settings
from knowledge_ark.knowledge import KnowledgeBase

ROOT = Path(__file__).resolve().parents[1]
TMP_ROOT = ROOT / ".tmp"
TMP_ROOT.mkdir(parents=True, exist_ok=True)


@contextlib.contextmanager
def workspace(prefix: str = "test") -> Iterator[Path]:
    """Create a temporary workspace under the project's .tmp directory.

    The DSH sandbox does not grant writes to the OS temp directory, so tests
    deliberately use a workspace-local scratch folder that is git-ignored.
    """

    # Do not use tempfile.mkdtemp here: under the DSH Windows sandbox its
    # directory mode interacts badly with the per-invocation workspace grant.
    # A plain uniquely named folder inherits the workspace ACL and is reliable.
    path = TMP_ROOT / f"{prefix}-{uuid.uuid4().hex[:10]}"
    path.mkdir(parents=True, exist_ok=False)
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def make_settings(root: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "data_dir": root / "data",
        "docs_dir": root / "knowledge",
    }
    values.update(overrides)
    return Settings(**values)


def write_docs(root: Path, docs: dict[str, str]) -> Path:
    docs_dir = root / "knowledge"
    docs_dir.mkdir(parents=True, exist_ok=True)
    for name, text in docs.items():
        path = docs_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return docs_dir


def make_kb(
    root: Path,
    docs: dict[str, str] | None = None,
    **overrides: Any,
) -> tuple[Settings, KnowledgeBase]:
    if docs:
        write_docs(root, docs)
    else:
        (root / "knowledge").mkdir(parents=True, exist_ok=True)
    settings = make_settings(root, **overrides)
    kb = KnowledgeBase(settings)
    kb.reindex(force=True)
    return settings, kb


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def make_docx_bytes() -> bytes:
    """A minimal but valid-enough DOCX for our stdlib loader."""

    def paragraph(text: str, style: str | None = None) -> str:
        style_xml = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
        return (
            f"<w:p>{style_xml}<w:r><w:t>{html.escape(text)}</w:t></w:r></w:p>"
        )

    table = (
        "<w:tbl>"
        "<w:tr><w:tc><w:p><w:r><w:t>项目</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>标准</w:t></w:r></w:p></w:tc></w:tr>"
        "<w:tr><w:tc><w:p><w:r><w:t>住宿</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>600 元</w:t></w:r></w:p></w:tc></w:tr>"
        "</w:tbl>"
    )
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{_W}"><w:body>'
        + paragraph("差旅补充规定", "Heading1")
        + paragraph("本文件用于测试 DOCX 解析。", None)
        + paragraph("住宿标准", "Heading2")
        + table
        + "</w:body></w:document>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", document)
    return buffer.getvalue()


_S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def make_xlsx_bytes() -> bytes:
    workbook = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<workbook xmlns="{_S}" xmlns:r="{_R}"><sheets>'
        '<sheet name="课程表" sheetId="1" r:id="rId1"/>'
        "</sheets></workbook>"
    )
    relationships = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        'Target="worksheets/sheet1.xml"/>'
        "</Relationships>"
    )
    sheet = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<worksheet xmlns="{_S}"><sheetData>'
        '<row r="1">'
        '<c r="A1" t="inlineStr"><is><t>课程</t></is></c>'
        '<c r="B1" t="inlineStr"><is><t>完成时限</t></is></c>'
        "</row>"
        '<row r="2">'
        '<c r="A2" t="inlineStr"><is><t>信息安全基础</t></is></c>'
        '<c r="B2" t="inlineStr"><is><t>入职 30 天内</t></is></c>'
        "</row>"
        "</sheetData></worksheet>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/workbook.xml", workbook)
        zf.writestr("xl/_rels/workbook.xml.rels", relationships)
        zf.writestr("xl/worksheets/sheet1.xml", sheet)
    return buffer.getvalue()


_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_P = "http://schemas.openxmlformats.org/presentationml/2006/main"


def make_pptx_bytes() -> bytes:
    def slide_xml(paragraphs: list[str]) -> str:
        content = "".join(
            f"<a:p><a:r><a:t>{html.escape(text)}</a:t></a:r></a:p>" for text in paragraphs
        )
        return (
            '<?xml version="1.0" encoding="UTF-8"?>'
            f'<p:sld xmlns:p="{_P}" xmlns:a="{_A}"><p:cSld><p:spTree><p:sp>'
            f"<p:txBody>{content}</p:txBody>"
            "</p:sp></p:spTree></p:cSld></p:sld>"
        )

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("ppt/slides/slide1.xml", slide_xml(["季度全员会", "每季度举行一次"]))
        zf.writestr("ppt/slides/slide2.xml", slide_xml(["时间安排", "最后一个周五 15:00"]))
    return buffer.getvalue()
