from __future__ import annotations

import importlib.util
import io
import unittest
import zipfile

from knowledge_ark.chunking import chunk_document, split_sections
from knowledge_ark.loaders import (
    DocumentParseError,
    UnsupportedFormatError,
    parse_bytes,
    parse_file,
)

from tests.helpers import make_docx_bytes, make_pptx_bytes, make_xlsx_bytes


class LoaderTests(unittest.TestCase):
    def test_markdown_html_csv_and_json(self) -> None:
        markdown = parse_bytes("guide.md", "# 指南\n\n## 第一节\n内容".encode("utf-8"))
        self.assertEqual(markdown.title, "指南")
        self.assertIn("内容", markdown.text)
        self.assertEqual(markdown.loader, "text")

        page = (
            "<html><head><style>.x{color:red}</style><script>alert(1)</script></head>"
            "<body><h1>差旅页面</h1><p>住宿 600 元。</p><ul><li>提前申请</li></ul></body></html>"
        ).encode("utf-8")
        parsed_html = parse_bytes("page.html", page)
        self.assertIn("# 差旅页面", parsed_html.text)
        self.assertIn("- 提前申请", parsed_html.text)
        self.assertNotIn("alert", parsed_html.text)
        self.assertNotIn("color:red", parsed_html.text)

        csv_doc = parse_bytes("data.csv", "姓名,部门\n张三,研发\n".encode("utf-8"))
        self.assertIn("姓名 | 部门", csv_doc.text)
        self.assertIn("张三 | 研发", csv_doc.text)
        self.assertEqual(parse_bytes("data.tsv", b"a\tb\nc\td\n").text, "a | b\nc | d")

        json_doc = parse_bytes("data.json", '{"名称":"知源","版本":1}'.encode("utf-8"))
        self.assertIn('"名称": "知源"', json_doc.text)
        self.assertEqual(json_doc.title, "data")

    def test_encodings_are_supported(self) -> None:
        gbk = parse_bytes("gbk.txt", "# 中文标题\n正文".encode("gb18030"))
        self.assertIn("中文标题", gbk.text)
        utf16 = parse_bytes("utf16.txt", "# 另一份资料\n正文".encode("utf-16"))
        self.assertIn("另一份资料", utf16.text)

    def test_docx_loader_reads_headings_and_tables(self) -> None:
        doc = parse_bytes("demo.docx", make_docx_bytes())
        self.assertEqual(doc.loader, "docx")
        self.assertEqual(doc.title, "差旅补充规定")
        self.assertIn("## 住宿标准", doc.text)
        self.assertIn("住宿 | 600 元", doc.text)

    def test_xlsx_loader_reads_sheet_rows(self) -> None:
        doc = parse_bytes("demo.xlsx", make_xlsx_bytes())
        self.assertEqual(doc.loader, "xlsx")
        self.assertIn("## 工作表：课程表", doc.text)
        self.assertIn("信息安全基础 | 入职 30 天内", doc.text)

    def test_pptx_loader_reads_slides_in_order(self) -> None:
        doc = parse_bytes("demo.pptx", make_pptx_bytes())
        self.assertEqual(doc.loader, "pptx")
        self.assertLess(doc.text.index("第 1 页"), doc.text.index("第 2 页"))
        self.assertIn("最后一个周五 15:00", doc.text)

    @unittest.skipUnless(importlib.util.find_spec("pypdf"), "pypdf is optional")
    def test_pdf_loader_reads_chinese_text(self) -> None:
        from scripts.make_demo_formats import _build_demo_pdf

        doc = parse_bytes("travel.pdf", _build_demo_pdf())
        self.assertEqual(doc.loader, "pdf")
        self.assertIn("航班延误与取消", doc.text)
        self.assertIn("航班异常", doc.text)

    def test_invalid_and_unsupported_files_raise_clear_errors(self) -> None:
        with self.assertRaises(UnsupportedFormatError):
            parse_bytes("legacy.doc", b"not a zip")
        with self.assertRaises(UnsupportedFormatError):
            parse_bytes("script.exe", b"MZ")
        with self.assertRaises(DocumentParseError):
            parse_bytes("broken.docx", b"not a zip")
        with self.assertRaises(DocumentParseError):
            parse_bytes("empty.md", b"")
        with self.assertRaises(DocumentParseError):
            parse_bytes("bad.json", b"{not json")
        with self.assertRaises(DocumentParseError):
            parse_file("does-not-exist.docx")

    def test_empty_zip_and_malformed_xml(self) -> None:
        for name in ("empty.docx", "empty.pptx"):
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w") as zf:
                zf.writestr("placeholder.txt", "x")
            with self.assertRaises(DocumentParseError):
                parse_bytes(name, buffer.getvalue())


class ChunkingTests(unittest.TestCase):
    def test_sections_and_stable_chunk_ids(self) -> None:
        text = "# 总标题\n\n## 年假\n每年 5 天。\n\n## 病假\n每年 10 天。"
        sections = split_sections(text)
        self.assertEqual([section.heading for section in sections], ["总标题 > 年假", "总标题 > 病假"])
        chunks = chunk_document(text, "doc_1", "总标题")
        self.assertEqual(len(chunks), 2)
        self.assertEqual(chunks[0].heading, "总标题 > 年假")
        again = chunk_document(text, "doc_1", "总标题")
        self.assertEqual([chunk.id for chunk in chunks], [chunk.id for chunk in again])
        self.assertTrue(all(chunk.id.startswith("chk_") for chunk in chunks))
        self.assertEqual([chunk.ordinal for chunk in chunks], [0, 1])
        self.assertTrue(all(chunk.char_start < chunk.char_end for chunk in chunks))

    def test_long_section_respects_limit_and_overlaps(self) -> None:
        sentences = "".join(f"第{i}条规定说明员工应当按照流程提交申请。" for i in range(1, 24))
        text = "# 长制度\n\n## 规定\n" + sentences
        chunks = chunk_document(text, "doc_long", "长制度", max_chars=160, overlap=30)
        self.assertGreater(len(chunks), 2)
        self.assertTrue(all(len(chunk.text) <= 160 for chunk in chunks))
        # Consecutive chunks should share some text because of the overlap.
        shared = set(chunks[0].text[-40:]) & set(chunks[1].text[:40])
        self.assertTrue(shared)
        self.assertTrue(any("第1条" in chunk.text for chunk in chunks))
        self.assertTrue(any("第23条" in chunk.text for chunk in chunks))

    def test_no_heading_text_still_chunks(self) -> None:
        chunks = chunk_document("普通文本，没有标题。", "doc_x", "文件名")
        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0].heading, "文件名")

    def test_invalid_chunk_parameters(self) -> None:
        with self.assertRaises(ValueError):
            chunk_document("text", "doc", "title", max_chars=50)
        with self.assertRaises(ValueError):
            chunk_document("text", "doc", "title", max_chars=100, overlap=100)


if __name__ == "__main__":
    unittest.main()
