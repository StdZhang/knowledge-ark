"""Multi-format document loaders.

Markdown/text/CSV/JSON/HTML and modern Office files are parsed with the Python
standard library.  PDF text extraction uses the optional ``pypdf`` package.
All loaders return normalised text whose Markdown headings preserve useful
section context for citations.
"""

from __future__ import annotations

import csv
import io
import json
import posixpath
import re
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree as ET

from .models import LoadedDocument
from .text import clean_document, md_heading

MAX_SOURCE_BYTES = 25 * 1024 * 1024
MAX_ZIP_UNCOMPRESSED = 80 * 1024 * 1024
MAX_ZIP_MEMBERS = 3000

TEXT_EXTENSIONS = {".md", ".markdown", ".txt", ".rst", ".log"}
SUPPORTED_EXTENSIONS = TEXT_EXTENSIONS | {
    ".csv",
    ".tsv",
    ".json",
    ".html",
    ".htm",
    ".docx",
    ".xlsx",
    ".pptx",
    ".pdf",
}

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


class UnsupportedFormatError(ValueError):
    """Raised for a file type the project does not know how to read."""


class DocumentParseError(RuntimeError):
    """Raised when a supported file cannot be decoded safely."""


def _decode_text(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            pass
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _check_zip(zf: zipfile.ZipFile) -> None:
    infos = zf.infolist()
    if len(infos) > MAX_ZIP_MEMBERS:
        raise DocumentParseError("压缩容器成员过多，已拒绝解析")
    total = sum(info.file_size for info in infos)
    if total > MAX_ZIP_UNCOMPRESSED:
        raise DocumentParseError("压缩容器展开后过大，已拒绝解析")


def _open_zip(data: bytes, label: str) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError) as exc:
        raise DocumentParseError(f"{label} 不是有效的 Office Open XML 文件") from exc


def _title_from_markdown(text: str, fallback: str) -> str:
    for line in text.splitlines():
        heading = md_heading(line)
        if heading and heading[0] == 1 and heading[1]:
            return heading[1].strip()[:160]
    return fallback


class _HTMLTextExtractor(HTMLParser):
    _SKIP = {"script", "style", "noscript", "template", "svg"}
    _BLOCK = {"p", "div", "section", "article", "header", "footer", "tr", "table", "ul", "ol"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._SKIP:
            self.skip_depth += 1
            return
        if self.skip_depth:
            return
        if re.fullmatch(r"h[1-6]", tag):
            self.parts.append("\n\n" + "#" * int(tag[1]) + " ")
        elif tag == "li":
            self.parts.append("\n- ")
        elif tag in ("td", "th"):
            self.parts.append(" | ")
        elif tag == "br":
            self.parts.append("\n")
        elif tag in self._BLOCK:
            self.parts.append("\n\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIP:
            self.skip_depth = max(0, self.skip_depth - 1)
            return
        if self.skip_depth:
            return
        if re.fullmatch(r"h[1-6]", tag) or tag in ("p", "li", "tr"):
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.skip_depth:
            self.parts.append(data)

    def text(self) -> str:
        return "".join(self.parts)


def _parse_html(data: bytes) -> str:
    parser = _HTMLTextExtractor()
    parser.feed(_decode_text(data))
    parser.close()
    return clean_document(parser.text())


def _docx_paragraph_text(paragraph: ET.Element) -> str:
    return "".join(node.text or "" for node in paragraph.iter(_W + "t")).strip()


def _docx_paragraph_style(paragraph: ET.Element) -> str:
    properties = paragraph.find(_W + "pPr")
    if properties is None:
        return ""
    style = properties.find(_W + "pStyle")
    return (style.get(_W + "val") or "") if style is not None else ""


def _parse_docx(data: bytes) -> str:
    with _open_zip(data, "DOCX") as zf:
        _check_zip(zf)
        try:
            xml = zf.read("word/document.xml")
        except KeyError as exc:
            raise DocumentParseError("DOCX 缺少 word/document.xml") from exc
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise DocumentParseError("DOCX XML 无法解析") from exc
    body = root.find(_W + "body")
    if body is None:
        raise DocumentParseError("DOCX 没有文档正文")

    blocks: list[str] = []
    for child in body:
        if child.tag == _W + "p":
            text = _docx_paragraph_text(child)
            if not text:
                continue
            style = _docx_paragraph_style(child)
            heading_level = None
            heading_match = re.search(r"(?:heading|标题)\s*(\d+)", style, re.IGNORECASE)
            if heading_match:
                heading_level = max(1, min(6, int(heading_match.group(1))))
            elif style.lower() in {"title", "标题"}:
                heading_level = 1
            if heading_level:
                blocks.append("#" * heading_level + " " + text)
            else:
                blocks.append(text)
        elif child.tag == _W + "tbl":
            rows: list[str] = []
            for row in child.findall(_W + "tr"):
                cells: list[str] = []
                for cell in row.findall(_W + "tc"):
                    cell_text = " ".join(
                        _docx_paragraph_text(p) for p in cell.findall(_W + "p")
                    ).strip()
                    cells.append(cell_text)
                if any(cells):
                    rows.append(" | ".join(cells))
            if rows:
                blocks.append("\n".join(rows))
    return "\n\n".join(blocks)


def _xlsx_cell_value(cell: ET.Element, shared: list[str]) -> str:
    cell_type = cell.get("t")
    if cell_type == "inlineStr":
        return "".join(node.text or "" for node in cell.iter(_S + "t")).strip()
    value_node = cell.find(_S + "v")
    raw = (value_node.text or "") if value_node is not None else ""
    if not raw:
        return ""
    if cell_type == "s":
        try:
            return shared[int(raw)].strip()
        except (ValueError, IndexError):
            return raw
    if cell_type == "b":
        return "TRUE" if raw == "1" else "FALSE"
    return raw.strip()


def _parse_xlsx(data: bytes) -> str:
    with _open_zip(data, "XLSX") as zf:
        _check_zip(zf)
        names = set(zf.namelist())
        try:
            workbook = ET.fromstring(zf.read("xl/workbook.xml"))
        except (KeyError, ET.ParseError) as exc:
            raise DocumentParseError("XLSX 缺少可读取的工作簿") from exc

        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            try:
                shared_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                for item in shared_root.findall(_S + "si"):
                    shared.append("".join(node.text or "" for node in item.iter(_S + "t")))
            except ET.ParseError as exc:
                raise DocumentParseError("XLSX 共享字符串无法解析") from exc

        relationships: dict[str, str] = {}
        rels_path = "xl/_rels/workbook.xml.rels"
        if rels_path in names:
            try:
                rels_root = ET.fromstring(zf.read(rels_path))
                for rel in rels_root:
                    rel_id = rel.get("Id")
                    target = rel.get("Target")
                    if rel_id and target:
                        relationships[rel_id] = target
            except ET.ParseError:
                pass

        sheets_node = workbook.find(_S + "sheets")
        if sheets_node is None:
            raise DocumentParseError("XLSX 没有工作表")

        sections: list[str] = []
        for sheet in sheets_node.findall(_S + "sheet"):
            sheet_name = sheet.get("name") or "Sheet"
            rel_id = sheet.get(_R + "id") or ""
            target = relationships.get(rel_id, "")
            if not target:
                continue
            if target.startswith("/"):
                target_path = target.lstrip("/")
            else:
                target_path = posixpath.normpath(posixpath.join("xl", target))
            if target_path not in names:
                continue
            try:
                sheet_root = ET.fromstring(zf.read(target_path))
            except ET.ParseError as exc:
                raise DocumentParseError(f"XLSX 工作表 {sheet_name} 无法解析") from exc
            rows: list[str] = []
            for row in sheet_root.iter(_S + "row"):
                values: list[str] = []
                for cell in row.findall(_S + "c"):
                    value = _xlsx_cell_value(cell, shared)
                    if value != "":
                        values.append(value)
                if values:
                    rows.append(" | ".join(values))
            section = f"## 工作表：{sheet_name}"
            if rows:
                section += "\n\n" + "\n".join(rows)
            sections.append(section)
        return "\n\n".join(sections)


def _parse_pptx(data: bytes) -> str:
    with _open_zip(data, "PPTX") as zf:
        _check_zip(zf)
        slide_names: list[tuple[int, str]] = []
        for name in zf.namelist():
            match = re.fullmatch(r"ppt/slides/slide(\d+)\.xml", name)
            if match:
                slide_names.append((int(match.group(1)), name))
        if not slide_names:
            raise DocumentParseError("PPTX 中没有找到幻灯片")
        slides: list[str] = []
        for number, name in sorted(slide_names):
            try:
                root = ET.fromstring(zf.read(name))
            except ET.ParseError as exc:
                raise DocumentParseError(f"PPTX 第 {number} 页无法解析") from exc
            paragraphs: list[str] = []
            for paragraph in root.iter(_A + "p"):
                text = "".join(node.text or "" for node in paragraph.iter(_A + "t")).strip()
                if text:
                    paragraphs.append(text)
            section = f"## 第 {number} 页"
            if paragraphs:
                section += "\n\n" + "\n".join(paragraphs)
            slides.append(section)
        return "\n\n".join(slides)


def _parse_pdf(data: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise DocumentParseError(
            "解析 PDF 需要可选依赖 pypdf：请运行 pip install -r requirements-optional.txt"
        ) from exc
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception as exc:  # pypdf raises several exception types
                raise DocumentParseError("PDF 已加密，无法读取") from exc
        pages: list[str] = []
        for index, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            if text:
                pages.append(f"## 第 {index} 页\n\n{text}")
    except DocumentParseError:
        raise
    except Exception as exc:
        raise DocumentParseError(f"PDF 解析失败：{exc}") from exc
    if not pages:
        raise DocumentParseError("PDF 未提取到文本（可能是扫描件，当前版本不做 OCR）")
    return "\n\n".join(pages)


def _parse_csv(data: bytes, delimiter: str) -> str:
    text = _decode_text(data)
    try:
        reader = csv.reader(io.StringIO(text), delimiter=delimiter)
        rows = []
        for row in reader:
            line = " | ".join(cell.strip() for cell in row).strip(" |")
            if line:
                rows.append(line)
    except csv.Error as exc:
        raise DocumentParseError(f"表格文本无法解析：{exc}") from exc
    return "\n".join(rows)


def parse_bytes(filename: str, data: bytes) -> LoadedDocument:
    """Parse file bytes based on the filename suffix."""

    name = Path(filename).name
    suffix = Path(name).suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        if suffix in {".doc", ".xls", ".ppt"}:
            raise UnsupportedFormatError(
                f"暂不支持旧版 Office 格式 {suffix}，请另存为 .docx / .xlsx / .pptx"
            )
        raise UnsupportedFormatError(f"暂不支持的文件类型：{suffix or '无扩展名'}")
    if len(data) > MAX_SOURCE_BYTES:
        raise DocumentParseError(
            f"文件超过 {MAX_SOURCE_BYTES // (1024 * 1024)} MB 的解析上限"
        )

    fallback_title = Path(name).stem.strip() or "未命名资料"
    if suffix in TEXT_EXTENSIONS:
        text = _decode_text(data)
        loader = "text"
    elif suffix in {".csv", ".tsv"}:
        text = _parse_csv(data, "\t" if suffix == ".tsv" else ",")
        loader = "csv"
    elif suffix == ".json":
        try:
            value = json.loads(_decode_text(data))
        except json.JSONDecodeError as exc:
            raise DocumentParseError(f"JSON 无法解析：{exc.msg}") from exc
        text = json.dumps(value, ensure_ascii=False, indent=2)
        loader = "json"
    elif suffix in {".html", ".htm"}:
        text = _parse_html(data)
        loader = "html"
    elif suffix == ".docx":
        text = _parse_docx(data)
        loader = "docx"
    elif suffix == ".xlsx":
        text = _parse_xlsx(data)
        loader = "xlsx"
    elif suffix == ".pptx":
        text = _parse_pptx(data)
        loader = "pptx"
    elif suffix == ".pdf":
        text = _parse_pdf(data)
        loader = "pdf"
    else:  # defensive: SUPPORTED_EXTENSIONS and this branch should stay in sync
        raise UnsupportedFormatError(f"暂不支持的文件类型：{suffix}")

    text = clean_document(text)
    if not text:
        raise DocumentParseError("文件中没有可索引的文本")
    title = _title_from_markdown(text, fallback_title)
    return LoadedDocument(
        title=title,
        text=text,
        loader=loader,
        metadata={"extension": suffix, "filename": name},
    )


def parse_file(path: str | Path) -> LoadedDocument:
    source = Path(path)
    if not source.is_file():
        raise DocumentParseError(f"文件不存在：{source}")
    if source.stat().st_size > MAX_SOURCE_BYTES:
        raise DocumentParseError(
            f"文件超过 {MAX_SOURCE_BYTES // (1024 * 1024)} MB 的解析上限"
        )
    try:
        data = source.read_bytes()
    except OSError as exc:
        raise DocumentParseError(f"无法读取文件：{exc}") from exc
    return parse_bytes(source.name, data)
