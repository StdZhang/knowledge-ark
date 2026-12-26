"""Knowledge-base orchestration: ingest, persist, search and manage sources."""

from __future__ import annotations

import json
import os
import re
import tempfile
import unicodedata
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from threading import RLock
from typing import Any

from .chunking import chunk_document
from .config import Settings
from .loaders import (
    MAX_SOURCE_BYTES,
    SUPPORTED_EXTENSIONS,
    DocumentParseError,
    UnsupportedFormatError,
    parse_bytes,
)
from .models import utc_now_iso
from .providers import Embedder, ProviderError, build_embedder
from .retrieval import HybridRetriever
from .text import sha256_bytes, stable_short_id

INDEX_SCHEMA = 1
_INVALID_FILENAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WINDOWS_RESERVED = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


class KnowledgeBaseError(RuntimeError):
    """Base class for knowledge-base failures."""


class IndexMismatchError(KnowledgeBaseError):
    """Raised when the persisted index was built with another configuration."""


class DocumentNotFoundError(KnowledgeBaseError):
    """Raised when a document id is not present in the current index."""


def sanitize_upload_name(filename: str) -> str:
    """Keep only a safe basename with a supported suffix."""

    name = unicodedata.normalize("NFKC", str(filename)).replace("\\", "/")
    name = name.rsplit("/", 1)[-1].strip().strip(".")
    name = _INVALID_FILENAME.sub("_", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    if not name:
        raise ValueError("文件名不能为空")
    suffix = Path(name).suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise UnsupportedFormatError(f"暂不支持的文件类型：{suffix or '无扩展名'}")
    stem = name[: -len(suffix)] or "未命名资料"
    if stem.upper() in _WINDOWS_RESERVED:
        stem = "_" + stem
    if len(stem) > 100:
        stem = stem[:100].rstrip()
    return stem + suffix


class KnowledgeBase:
    """Owns the in-memory index, its JSON persistence and source files."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.embedder: Embedder = build_embedder(settings)
        self._lock = RLock()
        self._index: dict[str, Any] | None = None
        self._retriever: HybridRetriever | None = None
        self._has_index_file = False
        self._stale_reason: str | None = "索引尚未建立"
        self._load_existing()

    # ------------------------------------------------------------------ index

    @property
    def needs_reindex(self) -> bool:
        return self._retriever is None or not self._has_index_file or self._stale_reason is not None

    @property
    def stale_reason(self) -> str | None:
        return self._stale_reason

    def _build_signature(self) -> str:
        payload = {
            "schema": INDEX_SCHEMA,
            "chunk_size": self.settings.chunk_size,
            "chunk_overlap": self.settings.chunk_overlap,
            "embedding": self.embedder.signature,
        }
        return sha256_bytes(json.dumps(payload, sort_keys=True).encode("utf-8"))[:16]

    def _embedding_info(self, dimensions: int) -> dict[str, Any]:
        return {
            "provider": self.settings.embedding_provider,
            "model": (
                "hash-ngram-v1"
                if self.settings.embedding_provider == "hashing"
                else self.settings.embedding_model
            ),
            "dimensions": dimensions,
            "signature": self.embedder.signature,
            "label": self.embedder.label,
        }

    def _empty_index(self) -> dict[str, Any]:
        return {
            "schema": INDEX_SCHEMA,
            "signature": self._build_signature(),
            "built_at": None,
            "embedding": self._embedding_info(0),
            "documents": [],
            "chunks": [],
            "errors": [],
        }

    def _make_retriever(self, index: dict[str, Any]) -> HybridRetriever:
        return HybridRetriever(
            index.get("documents", []),
            index.get("chunks", []),
            self.embedder,
            top_k=self.settings.top_k,
            bm25_weight=self.settings.bm25_weight,
            vector_weight=self.settings.vector_weight,
            rrf_k=self.settings.rrf_k,
        )

    def _load_existing(self) -> None:
        path = self.settings.index_file
        if not path.is_file():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            self._stale_reason = f"索引文件无法读取（{exc}），需要重建"
            return
        if not isinstance(data, dict) or data.get("schema") != INDEX_SCHEMA:
            self._stale_reason = "索引版本与当前程序不一致，需要重建"
            return
        if data.get("signature") != self._build_signature():
            self._stale_reason = "切片或向量配置已变化，需要重建索引"
            return
        try:
            if not isinstance(data.get("documents"), list) or not isinstance(data.get("chunks"), list):
                raise ValueError("documents/chunks 不是列表")
            for chunk in data["chunks"]:
                if not isinstance(chunk.get("vector"), list):
                    raise ValueError("片段缺少向量")
            retriever = self._make_retriever(data)
        except Exception as exc:
            self._stale_reason = f"索引内容不完整（{exc}），需要重建"
            return
        self._index = data
        self._retriever = retriever
        self._has_index_file = True
        self._stale_reason = None

    def _discover(self) -> tuple[list[tuple[Path, str]], list[dict[str, str]]]:
        docs_dir = self.settings.docs_dir
        found: list[tuple[Path, str]] = []
        errors: list[dict[str, str]] = []
        if not docs_dir.exists():
            return found, errors
        for root, directories, files in os.walk(docs_dir, followlinks=False):
            root_path = Path(root)
            directories[:] = sorted(
                name
                for name in directories
                if not name.startswith(".") and not (root_path / name).is_symlink()
            )
            for name in sorted(files):
                path = root_path / name
                if name.startswith(".") or name.startswith("~$") or path.is_symlink():
                    continue
                if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
                    continue
                relative = path.relative_to(docs_dir).as_posix()
                if path.stat().st_size > MAX_SOURCE_BYTES:
                    errors.append(
                        {
                            "source": relative,
                            "error": f"文件超过 {MAX_SOURCE_BYTES // (1024 * 1024)} MB 的解析上限",
                        }
                    )
                    continue
                found.append((path, relative))
        found.sort(key=lambda item: item[1])
        return found, errors

    def reindex(self, force: bool = False) -> dict[str, Any]:
        """Rebuild the index when sources/configuration changed.

        Parsing one bad document is recorded in ``errors`` and does not abort
        the rest of the build.  Embedding-service failures, by contrast, abort
        before replacing the old persisted index.
        """

        self.settings.ensure_dirs()
        with self._lock:
            files, discovery_errors = self._discover()
            fingerprints: dict[str, str] = {}
            raw_files: dict[str, bytes] = {}
            for path, relative in files:
                try:
                    data = path.read_bytes()
                except OSError as exc:
                    discovery_errors.append({"source": relative, "error": f"无法读取：{exc}"})
                    continue
                raw_files[relative] = data
                fingerprints[relative] = sha256_bytes(data)

            current = self._index
            current_hashes = (
                {doc.get("source"): doc.get("sha256") for doc in current.get("documents", [])}
                if current
                else {}
            )
            current_errors = current.get("errors", []) if current else []
            failed_hashes = {
                str(item.get("source")): item.get("sha256")
                for item in current_errors
                if item.get("sha256")
            }
            unchanged_failures = {
                source: sha for source, sha in fingerprints.items() if failed_hashes.get(source) == sha
            }
            expected_success = {
                source: sha
                for source, sha in fingerprints.items()
                if source not in unchanged_failures
            }
            if (
                not force
                and not self.needs_reindex
                and current is not None
                and all(item.get("sha256") for item in current_errors)
                and set(failed_hashes).issubset(fingerprints)
                and current_hashes == expected_success
                and current.get("signature") == self._build_signature()
            ):
                return {
                    "changed": False,
                    "documents": len(current.get("documents", [])),
                    "chunks": len(current.get("chunks", [])),
                    "errors": current.get("errors", []),
                    "built_at": current.get("built_at"),
                }

            documents: list[dict[str, Any]] = []
            pending_chunks: list[dict[str, Any]] = []
            errors = list(discovery_errors)
            now = utc_now_iso()
            for path, relative in files:
                data = raw_files.get(relative)
                if data is None:
                    continue
                try:
                    loaded = parse_bytes(relative, data)
                    doc_id = stable_short_id("doc_", relative, length=10)
                    doc_chunks = chunk_document(
                        loaded.text,
                        doc_id,
                        loaded.title,
                        max_chars=self.settings.chunk_size,
                        overlap=self.settings.chunk_overlap,
                    )
                    if not doc_chunks:
                        raise DocumentParseError("没有生成可检索的文本片段")
                except Exception as exc:
                    errors.append(
                        {
                            "source": relative,
                            "error": str(exc),
                            "sha256": fingerprints[relative],
                        }
                    )
                    continue

                modified = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat(
                    timespec="seconds"
                )
                documents.append(
                    {
                        "id": doc_id,
                        "title": loaded.title,
                        "source": relative,
                        "loader": loaded.loader,
                        "sha256": fingerprints[relative],
                        "chars": len(loaded.text),
                        "chunks": len(doc_chunks),
                        "modified_at": modified,
                        "indexed_at": now,
                        "metadata": loaded.metadata,
                    }
                )
                for chunk in doc_chunks:
                    pending_chunks.append(chunk.to_dict())

            if pending_chunks:
                titles = {doc["id"]: doc["title"] for doc in documents}
                embed_inputs = [
                    f"{titles.get(chunk['doc_id'], '')} {chunk['heading']} {chunk['text']}"
                    for chunk in pending_chunks
                ]
                vectors = self.embedder.embed(embed_inputs)
                if len(vectors) != len(pending_chunks):
                    raise ProviderError("向量数量与片段数量不一致，索引未更新")
                for chunk, vector in zip(pending_chunks, vectors):
                    chunk["vector"] = [round(float(value), 7) for value in vector]
                dimensions = len(vectors[0]) if vectors else 0
            else:
                dimensions = 0

            index = {
                "schema": INDEX_SCHEMA,
                "signature": self._build_signature(),
                "built_at": now,
                "embedding": self._embedding_info(dimensions),
                "documents": documents,
                "chunks": pending_chunks,
                "errors": errors,
            }
            retriever = self._make_retriever(index)
            self._save_index(index)

            self._index = index
            self._retriever = retriever
            self._has_index_file = True
            self._stale_reason = None
            return {
                "changed": True,
                "documents": len(documents),
                "chunks": len(pending_chunks),
                "errors": errors,
                "built_at": now,
            }

    def _save_index(self, index: dict[str, Any]) -> None:
        self.settings.data_dir.mkdir(parents=True, exist_ok=True)
        target = self.settings.index_file
        handle = tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=self.settings.data_dir,
            prefix="index-",
            suffix=".tmp",
            delete=False,
        )
        temp_path = Path(handle.name)
        try:
            with handle:
                json.dump(index, handle, ensure_ascii=False, separators=(",", ":"))
            os.replace(temp_path, target)
        except Exception:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    def ensure_ready(self) -> dict[str, Any]:
        """Load, rebuild on mismatch, and pick up changed source files."""

        return self.reindex(force=False)

    # ---------------------------------------------------------------- queries

    def _require_retriever(self) -> HybridRetriever:
        retriever = self._retriever
        if retriever is None or self._index is None:
            raise KnowledgeBaseError("知识库索引尚未建立，请先运行 reindex")
        return retriever

    def search(self, query: str, top_k: int | None = None) -> list[dict[str, Any]]:
        with self._lock:
            retriever = self._require_retriever()
        return retriever.search(query, top_k=top_k)

    def list_documents(self) -> list[dict[str, Any]]:
        with self._lock:
            documents = self._index.get("documents", []) if self._index else []
            return [dict(document) for document in documents]

    def document(self, doc_id: str) -> dict[str, Any] | None:
        for document in self.list_documents():
            if document.get("id") == doc_id:
                return document
        return None

    def read_document(self, doc_id: str, offset: int = 0, limit: int = 3) -> dict[str, Any]:
        with self._lock:
            if self._index is None:
                raise KnowledgeBaseError("知识库索引尚未建立，请先运行 reindex")
            document = next(
                (doc for doc in self._index.get("documents", []) if doc.get("id") == doc_id),
                None,
            )
            if document is None:
                raise DocumentNotFoundError(f"未找到文档：{doc_id}")
            chunks = [
                chunk for chunk in self._index.get("chunks", []) if chunk.get("doc_id") == doc_id
            ]
            chunks.sort(key=lambda chunk: int(chunk.get("ordinal", 0)))
            start = max(0, int(offset))
            count = max(1, min(5, int(limit)))
            selected = chunks[start : start + count]
            return {
                "document": {
                    "id": document["id"],
                    "title": document.get("title", ""),
                    "source": document.get("source", ""),
                    "chunks": len(chunks),
                },
                "offset": start,
                "chunks": [
                    {
                        "chunk_id": chunk.get("id"),
                        "ordinal": chunk.get("ordinal"),
                        "heading": chunk.get("heading", ""),
                        "text": chunk.get("text", ""),
                    }
                    for chunk in selected
                ],
                "has_more": start + len(selected) < len(chunks),
            }

    def document_contents(self, doc_id: str) -> dict[str, Any]:
        """Return a document with all chunks, for the read-only library view."""

        with self._lock:
            if self._index is None:
                raise KnowledgeBaseError("知识库索引尚未建立，请先运行 reindex")
            document = next(
                (doc for doc in self._index.get("documents", []) if doc.get("id") == doc_id),
                None,
            )
            if document is None:
                raise DocumentNotFoundError(f"未找到文档：{doc_id}")
            chunks = [
                chunk for chunk in self._index.get("chunks", []) if chunk.get("doc_id") == doc_id
            ]
            chunks.sort(key=lambda chunk: int(chunk.get("ordinal", 0)))
            return {
                "document": dict(document),
                "chunks": [
                    {
                        "chunk_id": chunk.get("id"),
                        "ordinal": chunk.get("ordinal"),
                        "heading": chunk.get("heading", ""),
                        "text": chunk.get("text", ""),
                    }
                    for chunk in chunks
                ],
            }

    # ------------------------------------------------------------ management

    def add_file(self, path: str | Path) -> dict[str, Any]:
        source = Path(path)
        if not source.is_file():
            raise DocumentParseError(f"文件不存在：{source}")
        return self.add_bytes(source.name, source.read_bytes())

    def add_bytes(self, filename: str, data: bytes) -> dict[str, Any]:
        """Validate, save into knowledge/uploads and rebuild the index."""

        name = sanitize_upload_name(filename)
        limit = self.settings.max_upload_mb * 1024 * 1024
        if len(data) > limit:
            raise DocumentParseError(f"文件超过上传上限 {self.settings.max_upload_mb} MB")
        if not data:
            raise DocumentParseError("不能导入空文件")
        # Parse before touching the corpus so a bad upload leaves no debris.
        parse_bytes(name, data)

        self.settings.ensure_dirs()
        uploads = self.settings.docs_dir / "uploads"
        if uploads.is_symlink():
            raise KnowledgeBaseError("knowledge/uploads 不能是符号链接")
        uploads.mkdir(parents=True, exist_ok=True)
        target = uploads / name
        stem, suffix = target.stem, target.suffix
        if target.exists():
            try:
                same = target.is_file() and not target.is_symlink() and target.read_bytes() == data
            except OSError:
                same = False
            if not same:
                for number in range(2, 1000):
                    candidate = uploads / f"{stem}-{number}{suffix}"
                    if not candidate.exists():
                        target = candidate
                        break
                else:
                    raise KnowledgeBaseError("同名文件过多，无法生成新的保存名称")

        if not target.exists():
            handle = tempfile.NamedTemporaryFile(
                mode="wb", dir=uploads, prefix="upload-", suffix=".tmp", delete=False
            )
            temp_path = Path(handle.name)
            try:
                with handle:
                    handle.write(data)
                os.replace(temp_path, target)
            except Exception:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass
                raise
        relative = target.relative_to(self.settings.docs_dir).as_posix()
        self.reindex(force=True)
        return {"source": relative, "name": target.name, "saved": True}

    def delete_document(self, doc_id: str) -> dict[str, Any]:
        with self._lock:
            if self._index is None:
                raise KnowledgeBaseError("知识库索引尚未建立")
            document = next(
                (doc for doc in self._index.get("documents", []) if doc.get("id") == doc_id),
                None,
            )
            if document is None:
                raise DocumentNotFoundError(f"未找到文档：{doc_id}")
            docs_root = self.settings.docs_dir.resolve()
            target = (docs_root / PurePosixPath(str(document.get("source", "")))).resolve()
            if not target.is_relative_to(docs_root):
                raise KnowledgeBaseError("文档路径不在知识库目录内，已拒绝删除")
            if target.is_file():
                target.unlink()
            self.reindex(force=True)
            return {"deleted": document}

    # ------------------------------------------------------------------ stats

    def stats(self) -> dict[str, Any]:
        with self._lock:
            index = self._index or self._empty_index()
            documents = index.get("documents", [])
            chunks = index.get("chunks", [])
            size = self.settings.index_file.stat().st_size if self.settings.index_file.is_file() else 0
            return {
                "documents": len(documents),
                "chunks": len(chunks),
                "total_chars": sum(int(doc.get("chars", 0)) for doc in documents),
                "index_bytes": size,
                "built_at": index.get("built_at"),
                "embedding": index.get("embedding", self._embedding_info(0)),
                "needs_reindex": self.needs_reindex,
                "stale_reason": self._stale_reason,
                "errors": index.get("errors", []),
                "top_k": self.settings.top_k,
                "bm25_weight": self.settings.bm25_weight,
                "vector_weight": self.settings.vector_weight,
                "docs_dir": str(self.settings.docs_dir),
                "index_file": str(self.settings.index_file),
            }
