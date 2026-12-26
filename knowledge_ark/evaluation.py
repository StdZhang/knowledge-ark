"""A small, reproducible evaluation harness over a JSONL question set."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .agent import KnowledgeAgent
from .models import utc_now_iso


def load_cases(path: str | Path) -> list[dict[str, Any]]:
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(f"评测集不存在：{source}")
    cases: list[dict[str, Any]] = []
    for line_number, raw in enumerate(source.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        try:
            case = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"评测集第 {line_number} 行不是有效 JSON：{exc.msg}") from exc
        if not isinstance(case, dict):
            raise ValueError(f"评测集第 {line_number} 行必须是 JSON 对象")
        if not case.get("id") or not case.get("question"):
            raise ValueError(f"评测集第 {line_number} 行缺少 id 或 question")
        cases.append(case)
    if not cases:
        raise ValueError("评测集为空")
    return cases


def _percent(numerator: int, denominator: int) -> float:
    return round((numerator / denominator) if denominator else 0.0, 4)


def evaluate(agent: KnowledgeAgent, cases: list[dict[str, Any]]) -> dict[str, Any]:
    """Run each case end-to-end and compute retrieval/answer/refusal metrics."""

    results: list[dict[str, Any]] = []
    answerable_total = 0
    refusal_total = 0
    retrieval_hits = 0
    term_hits = 0
    citation_hits = 0
    refusal_correct = 0
    passed_total = 0

    for case in cases:
        case_id = str(case["id"])
        question = str(case["question"])
        expected_source = str(case.get("expected_source") or "").strip()
        expected_terms = [str(term) for term in (case.get("expected_terms") or [])]
        expect_refusal = bool(case.get("expect_refusal", False))
        try:
            hits = agent.kb.search(question, top_k=agent.settings.top_k)
            sources = [str(hit.get("source", "")) for hit in hits]
            response = agent.answer(question, persist=False)
            answer = str(response.get("answer", ""))
            lowered_answer = answer.lower()
            missing_terms = [term for term in expected_terms if term.lower() not in lowered_answer]
            terms_ok = not missing_terms
            cited = bool(response.get("citations"))
            if expect_refusal:
                refusal_total += 1
                retrieval_hit = None
                passed = response.get("route") == "insufficient" and not cited
                if passed:
                    refusal_correct += 1
                reason = "正确拒答" if passed else f"未拒答（route={response.get('route')}）"
            else:
                answerable_total += 1
                retrieval_hit = bool(expected_source) and any(
                    source == expected_source or source.endswith(expected_source)
                    for source in sources
                )
                if retrieval_hit:
                    retrieval_hits += 1
                if terms_ok:
                    term_hits += 1
                if cited:
                    citation_hits += 1
                passed = retrieval_hit and terms_ok and cited
                reasons = []
                if not retrieval_hit:
                    reasons.append(f"期望来源 {expected_source} 未进入前 {agent.settings.top_k}")
                if not terms_ok:
                    reasons.append("回答缺少要点：" + "、".join(missing_terms))
                if not cited:
                    reasons.append("回答没有引用")
                reason = "通过" if passed else "；".join(reasons)
            if passed:
                passed_total += 1
            results.append(
                {
                    "id": case_id,
                    "question": question,
                    "expect_refusal": expect_refusal,
                    "expected_source": expected_source or None,
                    "expected_terms": expected_terms,
                    "retrieval_hit": retrieval_hit,
                    "terms_ok": terms_ok,
                    "missing_terms": missing_terms,
                    "cited": cited,
                    "passed": passed,
                    "reason": reason,
                    "route": response.get("route"),
                    "answer_mode": response.get("answer_mode"),
                    "answer": answer,
                    "sources": sources,
                    "timing_ms": response.get("timing_ms", {}).get("total"),
                }
            )
        except Exception as exc:
            results.append(
                {
                    "id": case_id,
                    "question": question,
                    "expect_refusal": expect_refusal,
                    "expected_source": expected_source or None,
                    "expected_terms": expected_terms,
                    "retrieval_hit": None,
                    "terms_ok": False,
                    "missing_terms": expected_terms,
                    "cited": False,
                    "passed": False,
                    "reason": f"执行异常：{type(exc).__name__}: {exc}",
                    "route": "error",
                    "answer_mode": "error",
                    "answer": "",
                    "sources": [],
                    "timing_ms": None,
                }
            )

    total = len(cases)
    latencies = [case["timing_ms"] for case in results if isinstance(case.get("timing_ms"), (int, float))]
    metrics = {
        "total": total,
        "passed": passed_total,
        "pass_rate": _percent(passed_total, total),
        "answerable": answerable_total,
        "refusal": refusal_total,
        "retrieval_hit_rate": _percent(retrieval_hits, answerable_total),
        "term_hit_rate": _percent(term_hits, answerable_total),
        "citation_rate": _percent(citation_hits, answerable_total),
        "refusal_accuracy": _percent(refusal_correct, refusal_total),
        "avg_latency_ms": round(sum(latencies) / len(latencies), 2) if latencies else 0.0,
    }
    return {
        "generated_at": utc_now_iso(),
        "settings": {
            "llm_provider": agent.settings.llm_provider,
            "llm_model": agent.settings.llm_model if agent.settings.is_generative else None,
            "embedding": agent.settings.embedding_label,
            "top_k": agent.settings.top_k,
            "bm25_weight": agent.settings.bm25_weight,
            "vector_weight": agent.settings.vector_weight,
        },
        "metrics": metrics,
        "cases": results,
    }
