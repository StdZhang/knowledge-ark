from __future__ import annotations

import json
import unittest
from dataclasses import replace
from pathlib import Path

from knowledge_ark.knowledge import (
    DocumentNotFoundError,
    KnowledgeBase,
    KnowledgeBaseError,
    sanitize_upload_name,
)
from knowledge_ark.loaders import DocumentParseError, UnsupportedFormatError
from knowledge_ark.providers import ProviderError

from tests.helpers import make_kb, make_settings, workspace, write_docs

LEAVE = (
    "# 员工假期制度\n\n## 年假\n员工入职满一年后，每年享有 5 天年假。\n\n"
    "## 病假\n员工每年享有 10 天带薪病假。\n"
)
TRAVEL = (
    "# 差旅制度\n\n## 住宿\n北京、上海、广州、深圳等一线城市住宿费上限为每晚 600 元。\n"
)


class KnowledgeBaseTests(unittest.TestCase):
    def test_reindex_search_persistence_and_incremental_updates(self) -> None:
        with workspace("kb") as root:
            settings, kb = make_kb(root, {"leave.md": LEAVE, "travel.md": TRAVEL})
            stats = kb.stats()
            self.assertEqual(stats["documents"], 2)
            self.assertEqual(stats["chunks"], 3)
            self.assertFalse(stats["needs_reindex"])
            self.assertGreater(stats["index_bytes"], 0)
            self.assertEqual(stats["errors"], [])
            hits = kb.search("年假有几天")
            self.assertEqual(hits[0]["source"], "leave.md")
            self.assertIn("年假", hits[0]["heading"])
            scores = [hit["score"] for hit in hits]
            self.assertEqual(scores, sorted(scores, reverse=True))
            self.assertEqual(kb.search("火星"), [])
            self.assertFalse(kb.reindex(force=False)["changed"])

            reopened = KnowledgeBase(settings)
            self.assertFalse(reopened.needs_reindex)
            self.assertEqual(reopened.search("住宿上限")[0]["source"], "travel.md")

            (root / "knowledge" / "leave.md").write_text(
                LEAVE + "\n## 调休\n调休有效期为 6 个月。\n", encoding="utf-8"
            )
            self.assertTrue(kb.reindex()["changed"])
            self.assertTrue(any("调休" in chunk for chunk in [hit["text"] for hit in kb.search("调休有效期")]))

            (root / "knowledge" / "travel.md").unlink()
            changed = kb.reindex()
            self.assertTrue(changed["changed"])
            self.assertEqual(changed["documents"], 1)
            self.assertFalse(any(doc["source"] == "travel.md" for doc in kb.list_documents()))

    def test_invalid_file_is_reported_without_aborting_build(self) -> None:
        with workspace("kb-bad") as root:
            write_docs(root, {"good.md": "# 可用资料\n\n内容是 42。"})
            bad = root / "knowledge" / "broken.docx"
            bad.write_bytes(b"not a zip file")
            kb = KnowledgeBase(make_settings(root))
            first = kb.reindex(force=True)
            self.assertEqual(first["documents"], 1)
            self.assertEqual(first["errors"][0]["source"], "broken.docx")
            again = kb.reindex(force=False)
            self.assertFalse(again["changed"])
            self.assertEqual(again["errors"][0]["source"], "broken.docx")
            self.assertEqual(kb.search("42")[0]["source"], "good.md")

            bad.write_bytes(b"still not a zip")
            retry = kb.reindex(force=False)
            self.assertTrue(retry["changed"])
            self.assertEqual(len(retry["errors"]), 1)

    def test_changed_build_configuration_marks_index_stale(self) -> None:
        with workspace("kb-config") as root:
            settings, kb = make_kb(root, {"leave.md": LEAVE})
            changed = settings.with_overrides(chunk_size=200)
            stale = KnowledgeBase(changed)
            self.assertTrue(stale.needs_reindex)
            self.assertIn("配置", stale.stale_reason or "")
            ready = stale.ensure_ready()
            self.assertTrue(ready["changed"])
            self.assertFalse(stale.needs_reindex)
            self.assertEqual(KnowledgeBase(changed).stats()["chunks"], stale.stats()["chunks"])

    def test_corrupt_index_is_rebuilt_on_demand(self) -> None:
        with workspace("kb-corrupt") as root:
            settings, kb = make_kb(root, {"leave.md": LEAVE})
            settings.index_file.write_text("{broken json", encoding="utf-8")
            reopened = KnowledgeBase(settings)
            self.assertTrue(reopened.needs_reindex)
            self.assertIn("索引文件", reopened.stale_reason or "")
            reopened.ensure_ready()
            self.assertEqual(reopened.stats()["documents"], 1)

    def test_add_bytes_manages_uploads_and_deduplicates(self) -> None:
        with workspace("kb-add") as root:
            settings, kb = make_kb(root, None, max_upload_mb=1)
            first = kb.add_bytes("policy.md", "# 新制度\n\n加班调休有效期为 6 个月。".encode("utf-8"))
            self.assertEqual(first["source"], "uploads/policy.md")
            self.assertTrue((root / "knowledge" / "uploads" / "policy.md").is_file())
            same = kb.add_bytes("policy.md", "# 新制度\n\n加班调休有效期为 6 个月。".encode("utf-8"))
            self.assertEqual(same["source"], "uploads/policy.md")
            self.assertEqual(kb.stats()["documents"], 1)
            second = kb.add_bytes("policy.md", "# 新制度\n\n年假为 8 天。".encode("utf-8"))
            self.assertEqual(second["source"], "uploads/policy-2.md")
            self.assertEqual(kb.stats()["documents"], 2)

            traversal = kb.add_bytes("..\\..\\folder\\evil.md", "# 安全测试\n\n路径穿越不应生效。".encode("utf-8"))
            self.assertEqual(traversal["source"], "uploads/evil.md")
            self.assertFalse((root / "evil.md").exists())
            reserved = kb.add_bytes("CON.md", "# 保留名\n\n测试 Windows 保留文件名。".encode("utf-8"))
            self.assertEqual(reserved["source"], "uploads/_CON.md")

            document = next(doc for doc in kb.list_documents() if doc["source"] == "uploads/policy.md")
            kb.delete_document(document["id"])
            self.assertFalse((root / "knowledge" / "uploads" / "policy.md").exists())
            self.assertFalse(any(doc["source"] == "uploads/policy.md" for doc in kb.list_documents()))

    def test_add_bytes_rejects_bad_input_without_leaving_files(self) -> None:
        with workspace("kb-reject") as root:
            _, kb = make_kb(root, None, max_upload_mb=1)
            with self.assertRaises(UnsupportedFormatError):
                kb.add_bytes("payload.exe", b"MZ")
            with self.assertRaises(DocumentParseError):
                kb.add_bytes("empty.md", b"")
            with self.assertRaises(DocumentParseError):
                kb.add_bytes("broken.docx", b"not a zip")
            with self.assertRaises(DocumentParseError):
                kb.add_bytes("too-large.txt", b"a" * (1024 * 1024 + 1))
            uploads = root / "knowledge" / "uploads"
            self.assertEqual(list(uploads.glob("*")) if uploads.exists() else [], [])
            self.assertEqual(kb.stats()["documents"], 0)

    def test_delete_document_refuses_paths_outside_corpus(self) -> None:
        with workspace("kb-delete") as root:
            _, kb = make_kb(root, {"leave.md": LEAVE})
            outside = root / "outside.md"
            outside.write_text("keep me", encoding="utf-8")
            kb._index["documents"][0]["source"] = "../outside.md"
            with self.assertRaises(KnowledgeBaseError):
                kb.delete_document(kb._index["documents"][0]["id"])
            self.assertTrue(outside.is_file())
            with self.assertRaises(DocumentNotFoundError):
                kb.delete_document("doc_missing")

    def test_read_document_and_embedding_failure_preserves_old_index(self) -> None:
        with workspace("kb-read") as root:
            settings, kb = make_kb(root, {"leave.md": LEAVE})
            document = kb.document(kb.list_documents()[0]["id"])
            self.assertIsNotNone(document)
            result = kb.read_document(document["id"], offset=0, limit=1)
            self.assertEqual(result["document"]["title"], "员工假期制度")
            self.assertEqual(len(result["chunks"]), 1)
            self.assertTrue(result["has_more"])
            with self.assertRaises(DocumentNotFoundError):
                kb.read_document("doc_missing")

            before_stats = kb.stats()
            before_hits = kb.search("年假")
            (root / "knowledge" / "leave.md").write_text("# 新内容\n\n完全不同。", encoding="utf-8")

            class FailingEmbedder:
                signature = kb.embedder.signature
                label = "failing"

                def embed(self, texts):
                    raise ProviderError("embedding service down")

            kb.embedder = FailingEmbedder()
            with self.assertRaises(ProviderError):
                kb.reindex(force=True)
            self.assertEqual(kb.stats()["documents"], before_stats["documents"])
            self.assertEqual(kb.search("年假")[0]["chunk_id"], before_hits[0]["chunk_id"])
            self.assertEqual(json.loads(settings.index_file.read_text(encoding="utf-8"))["documents"], kb._index["documents"])

    def test_sanitize_upload_name(self) -> None:
        self.assertEqual(sanitize_upload_name("../../报告.MD"), "报告.md")
        self.assertEqual(sanitize_upload_name("a:b?.txt"), "a_b_.txt")
        self.assertEqual(sanitize_upload_name("CON.pdf"), "_CON.pdf")
        with self.assertRaises(ValueError):
            sanitize_upload_name("...")
        with self.assertRaises(UnsupportedFormatError):
            sanitize_upload_name("notes.exe")


if __name__ == "__main__":
    unittest.main()
