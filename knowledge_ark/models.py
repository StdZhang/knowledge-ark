"""Small, explicit data models used across ingestion and retrieval."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


def utc_now_iso() -> str:
    """Return a second-precision UTC timestamp suitable for JSON."""

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class LoadedDocument:
    title: str
    text: str
    loader: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class Chunk:
    id: str
    doc_id: str
    ordinal: int
    text: str
    heading: str
    char_start: int
    char_end: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "doc_id": self.doc_id,
            "ordinal": self.ordinal,
            "text": self.text,
            "heading": self.heading,
            "char_start": self.char_start,
            "char_end": self.char_end,
        }


@dataclass
class Hit:
    chunk_id: str
    doc_id: str
    title: str
    source: str
    heading: str
    text: str
    ordinal: int
    bm25_rank: int | None
    vector_rank: int | None
    bm25_score: float
    vector_score: float
    score: float
    ref: int | None = None

    def to_dict(self, ref: int | None = None) -> dict[str, Any]:
        value = self.ref if ref is None else ref
        return {
            "chunk_id": self.chunk_id,
            "doc_id": self.doc_id,
            "title": self.title,
            "source": self.source,
            "heading": self.heading,
            "text": self.text,
            "ordinal": self.ordinal,
            "bm25_rank": self.bm25_rank,
            "vector_rank": self.vector_rank,
            "bm25_score": round(self.bm25_score, 5),
            "vector_score": round(self.vector_score, 5),
            "score": round(self.score, 5),
            "ref": value,
        }
