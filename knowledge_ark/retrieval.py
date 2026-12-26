"""BM25, vector scoring and reciprocal-rank-fusion hybrid retrieval."""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

from .models import Hit
from .providers import Embedder, HashingEmbedder
from .query_normalize import normalize_search_text
from .text import CJK_RANGE, EN_STOPWORDS, fold, query_tokens, strip_question_filler, tokenize

_CJK_COVERAGE_STOP = frozenset(
    "的了是有和与及在到为就都也很吗呢啊吧把被让给对从向于以之其这那请问多少怎么什么如何哪些能否会要"
)
_CJK_RE = re.compile(f"[{CJK_RANGE}]")
_LATIN_WORD_RE = re.compile(r"[a-z0-9]+")
_MIN_EVIDENCE_COVERAGE = 0.72
_MIN_TOKEN_COVERAGE = 0.45


class BM25Index:
    """Okapi BM25 over already-tokenised chunks."""

    def __init__(self, tokenized_documents: list[list[str]], k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self.n_docs = len(tokenized_documents)
        self.tfs = [Counter(tokens) for tokens in tokenized_documents]
        self.lengths = [len(tokens) for tokens in tokenized_documents]
        self.avgdl = (sum(self.lengths) / self.n_docs) if self.n_docs else 0.0
        self.postings: dict[str, list[tuple[int, int]]] = {}
        for index, term_freqs in enumerate(self.tfs):
            for term, frequency in term_freqs.items():
                self.postings.setdefault(term, []).append((index, frequency))
        self.idf = {
            term: math.log(1 + (self.n_docs - len(items) + 0.5) / (len(items) + 0.5))
            for term, items in self.postings.items()
        }

    def scores(self, query_tokens: list[str]) -> list[float]:
        result = [0.0] * self.n_docs
        if not self.n_docs or not self.avgdl:
            return result
        for term in query_tokens:
            postings = self.postings.get(term)
            if not postings:
                continue
            idf = self.idf.get(term, 0.0)
            for doc_index, frequency in postings:
                denominator = frequency + self.k1 * (
                    1 - self.b + self.b * self.lengths[doc_index] / self.avgdl
                )
                result[doc_index] += idf * frequency * (self.k1 + 1) / denominator
        return result

    def ranking(self, query_tokens: list[str], limit: int) -> list[tuple[int, float]]:
        values = self.scores(query_tokens)
        order = [index for index, score in enumerate(values) if score > 0]
        order.sort(key=lambda index: (-values[index], index))
        return [(index, values[index]) for index in order[:limit]]


class VectorIndex:
    """Exact cosine similarity using normalised vectors from the embedder."""

    def __init__(self, vectors: list[list[float]]) -> None:
        self.vectors = vectors
        self.dimensions = len(vectors[0]) if vectors else 0

    def scores(self, query_vector: list[float]) -> list[float]:
        if self.dimensions and len(query_vector) != self.dimensions:
            raise ValueError(
                f"查询向量维度 {len(query_vector)} 与索引维度 {self.dimensions} 不一致，请重新索引"
            )
        return [
            sum(left * right for left, right in zip(vector, query_vector))
            for vector in self.vectors
        ]

    def ranking(self, query_vector: list[float], limit: int, minimum: float = 0.0) -> list[tuple[int, float]]:
        values = self.scores(query_vector)
        order = [index for index, score in enumerate(values) if score > minimum]
        order.sort(key=lambda index: (-values[index], index))
        return [(index, values[index]) for index in order[:limit]]


class HybridRetriever:
    """Combine a lexical ranking and a vector ranking with weighted RRF."""

    def __init__(
        self,
        documents: list[dict[str, Any]],
        chunks: list[dict[str, Any]],
        embedder: Embedder,
        *,
        top_k: int = 5,
        bm25_weight: float = 0.55,
        vector_weight: float = 0.45,
        rrf_k: int = 60,
        hashing_min_similarity: float = 0.10,
    ) -> None:
        self.documents = {str(doc["id"]): doc for doc in documents}
        self.chunks = chunks
        self.embedder = embedder
        self.top_k = top_k
        self.bm25_weight = bm25_weight
        self.vector_weight = vector_weight
        self.rrf_k = rrf_k
        self.hashing_min_similarity = hashing_min_similarity
        tokenized: list[list[str]] = []
        for chunk in chunks:
            doc = self.documents.get(str(chunk["doc_id"]), {})
            lexical_text = f"{doc.get('title', '')} {chunk.get('heading', '')} {chunk.get('text', '')}"
            tokenized.append(tokenize(lexical_text))
        self.bm25 = BM25Index(tokenized)
        self.vectors = VectorIndex([list(chunk.get("vector", [])) for chunk in chunks])

    def search(self, query: str, top_k: int | None = None) -> list[dict[str, Any]]:
        limit = max(1, min(int(top_k or self.top_k), 20))
        if not self.chunks:
            return []
        focused = strip_question_filler(query)
        query_terms = tokenize(focused) or tokenize(query)
        if not query_terms:
            return []

        candidate_limit = max(limit * 4, 24)
        bm25_options = self.bm25.ranking(query_terms, candidate_limit)
        query_vector = self.embedder.embed([focused])[0]
        # A hashing vector always has some accidental overlap, so require a
        # minimal cosine floor to avoid injecting pure noise into the fusion.
        vector_floor = self.hashing_min_similarity if isinstance(self.embedder, HashingEmbedder) else 0.0
        vector_options = self.vectors.ranking(query_vector, candidate_limit, minimum=vector_floor)

        bm25_rank = {index: rank for rank, (index, _score) in enumerate(bm25_options)}
        bm25_scores = dict(bm25_options)
        vector_rank = {index: rank for rank, (index, _score) in enumerate(vector_options)}
        vector_scores = dict(vector_options)
        candidates = sorted(set(bm25_rank) | set(vector_rank))

        fused: list[tuple[float, int]] = []
        for index in candidates:
            score = 0.0
            if index in bm25_rank:
                score += self.bm25_weight / (self.rrf_k + bm25_rank[index] + 1)
            if index in vector_rank:
                score += self.vector_weight / (self.rrf_k + vector_rank[index] + 1)
            fused.append((score, index))
        fused.sort(
            key=lambda item: (
                -item[0],
                -bm25_scores.get(item[1], 0.0),
                -vector_scores.get(item[1], 0.0),
                item[1],
            )
        )

        hits: list[dict[str, Any]] = []
        for score, index in fused[:limit]:
            chunk = self.chunks[index]
            doc = self.documents.get(str(chunk["doc_id"]), {})
            hit = Hit(
                chunk_id=str(chunk["id"]),
                doc_id=str(chunk["doc_id"]),
                title=str(doc.get("title", "")),
                source=str(doc.get("source", "")),
                heading=str(chunk.get("heading", "")),
                text=str(chunk.get("text", "")),
                ordinal=int(chunk.get("ordinal", 0)),
                bm25_rank=bm25_rank.get(index),
                vector_rank=vector_rank.get(index),
                bm25_score=bm25_scores.get(index, 0.0),
                vector_score=vector_scores.get(index, 0.0),
                score=score,
            )
            hits.append(hit.to_dict())
        return hits


def _coverage_units(text: str) -> list[tuple[str, str]]:
    """Extract content units used by the offline sufficiency heuristic."""

    focused = fold(strip_question_filler(text))
    units: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for char in focused:
        if _CJK_RE.fullmatch(char) and char not in _CJK_COVERAGE_STOP:
            unit = ("c", char)
            if unit not in seen:
                seen.add(unit)
                units.append(unit)
    for word in _LATIN_WORD_RE.findall(focused):
        if word in EN_STOPWORDS:
            continue
        unit = ("w", word)
        if unit not in seen:
            seen.add(unit)
            units.append(unit)
    return units


def assess_evidence(query: str, hits: list[dict[str, Any]]) -> dict[str, Any]:
    """Estimate whether the top evidence covers the question's content units.

    This is an intentionally simple, inspectable heuristic for the offline
    baseline.  It is not a calibrated probability and is not needed to be
    perfect for a generative model, which validates its own evidence.
    """

    units = _coverage_units(query)
    wanted_tokens = set(query_tokens(query))
    if not units:
        return {
            "sufficient": False,
            "coverage": 0.0,
            "token_coverage": 0.0,
            "matched_units": 0,
            "query_units": 0,
            "matched": [],
            "missing": [],
            "missing_tokens": [],
            "reason": "问题中没有可用于匹配的实词",
        }
    top = hits[:3]
    if not top:
        return {
            "sufficient": False,
            "coverage": 0.0,
            "token_coverage": 0.0,
            "matched_units": 0,
            "query_units": len(units),
            "matched": [],
            "missing": [value for _, value in units],
            "missing_tokens": sorted(wanted_tokens),
            "reason": "知识库没有召回任何片段",
        }
    evidence_text = normalize_search_text(
        " ".join(
            f"{hit.get('title', '')} {hit.get('heading', '')} {hit.get('text', '')}" for hit in top
        )
    )
    evidence_cjk = {char for char in evidence_text if _CJK_RE.fullmatch(char)}
    evidence_words = set(_LATIN_WORD_RE.findall(evidence_text))
    matched: list[str] = []
    missing: list[str] = []
    for kind, value in units:
        found = value in evidence_cjk if kind == "c" else value in evidence_words
        (matched if found else missing).append(value)
    coverage = len(matched) / len(units) if units else 0.0
    evidence_tokens = set(tokenize(evidence_text))
    matched_tokens = sorted(wanted_tokens & evidence_tokens)
    missing_tokens = sorted(wanted_tokens - evidence_tokens)
    token_coverage = len(matched_tokens) / len(wanted_tokens) if wanted_tokens else 0.0
    sufficient = coverage >= _MIN_EVIDENCE_COVERAGE and token_coverage >= _MIN_TOKEN_COVERAGE
    if sufficient and len(units) >= 3 and len(matched) < 2:
        sufficient = False
    if sufficient:
        reason = (
            f"前 {len(top)} 个片段覆盖 {coverage:.0%} 的关键词、"
            f"{token_coverage:.0%} 的词组"
        )
    else:
        missing_preview = missing_tokens[:8] or missing[:8]
        if coverage < _MIN_EVIDENCE_COVERAGE:
            lead = f"关键词覆盖不足（{coverage:.0%}）"
        else:
            lead = f"词组覆盖不足（{token_coverage:.0%}）"
        reason = f"{lead}，缺少：{', '.join(missing_preview) or '关键信息'}"
    return {
        "sufficient": sufficient,
        "coverage": round(coverage, 4),
        "token_coverage": round(token_coverage, 4),
        "matched_units": len(matched),
        "query_units": len(units),
        "matched": matched,
        "missing": missing,
        "missing_tokens": missing_tokens,
        "reason": reason,
    }
