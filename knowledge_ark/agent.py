"""The Agent runtime: RAG first, then a bounded ReAct/function-calling loop.

The offline baseline composes answers by quoting retrieved sentences.  With
Ollama or an OpenAI-compatible model configured, the same runtime first asks
for a grounded RAG answer, validates its citation markers, and otherwise enters
a tool loop.  Only a short decision summary is stored; hidden chain-of-thought
is neither requested nor displayed.
"""

from __future__ import annotations

import json
import math
import re
import time
import unicodedata
from datetime import datetime
from typing import Any, Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .config import Settings
from .conversation import (
    CHAT_INTENT_LABELS,
    chat_system_prompt,
    detect_chat_intent,
    has_service_voice,
    is_general_conversation,
    offline_chat_reply,
    polish_chat_reply,
)
from .knowledge import KnowledgeBase
from .memory import MemoryStore
from .models import utc_now_iso
from .providers import LLMProvider, ProviderError, build_llm
from .retrieval import assess_evidence
from .text import (
    CJK_RANGE,
    compact_excerpt,
    fold,
    is_followup_question,
    query_tokens,
    rewrite_followup,
    split_sentences,
    strip_question_filler,
    tokenize,
)
from .tools import ToolError, ToolRegistry, build_tool_registry, safe_calculate

INSUFFICIENT_ANSWER = (
    "手头的资料里没找到相关内容，我就不乱猜了。"
    "你可以换个更具体的说法，或者把相关文件补进来再问我。"
)

_GROUNDED_SYSTEM = """你是知源。只根据【资料】回答，简洁自然，像同事转述。
每个事实句末尾必须带 [编号]，例如：[1]。没有 [编号] 的回答无效。
示例：
【资料】
[1] 入职满一年后，每年享有 5 天年假。
【用户问题】
年假有几天？
【回答】
入职满一年后，每年有 5 天年假 [1]。
注意：回答必须保留 [编号]；资料不够就只输出 INSUFFICIENT。不要写“根据资料”“综上所述”，不要补充资料外内容。
"""

_CALC_CUE_RE = re.compile(
    r"计算|算一下|算一算|等于多少|等于几|结果是多少|合计|总计|一共多少|总共多少|求和|"
    r"\b(?:calculate|compute|evaluate|sum|total)\b",
    re.IGNORECASE,
)
_TIME_QUERY_RE = re.compile(
    r"(?:现在|今天|当前|目前|此刻).{0,12}(?:几点|时间|日期|几号|星期几|周几)|"
    r"(?:what time|what(?:'s| is) the (?:current )?(?:time|date)|today'?s date)",
    re.IGNORECASE,
)
_DATE_LIKE_RE = re.compile(r"\d{4}\s*-\s*\d{1,2}\s*-\s*\d{1,2}")
_MATH_RUN_RE = re.compile(r"[0-9a-zA-Z_+\-*/().,%^\s]+")
_CJK_RE = re.compile(f"[{CJK_RANGE}]")


class GroundedAnswerRejected(RuntimeError):
    """The generative answer failed a local citation/source check."""


def _truncate_observation(text: str, limit: int = 6000) -> str:
    text = str(text)
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def parse_react_json(text: str) -> dict[str, Any]:
    """Parse one JSON object from model output, tolerating fenced blocks."""

    raw = text.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
        raw = re.sub(r"\s*```$", "", raw)
    start = raw.find("{")
    end = raw.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("未找到 JSON 对象")
    try:
        value = json.loads(raw[start : end + 1])
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON 解析失败：{exc.msg}") from exc
    if not isinstance(value, dict):
        raise ValueError("输出必须是一个 JSON 对象")
    return value


def _extract_arithmetic_expression(question: str) -> str | None:
    normalized = unicodedata.normalize("NFKC", question)
    normalized = normalized.replace("×", "*").replace("÷", "/").replace("−", "-")
    for run in _MATH_RUN_RE.findall(normalized):
        candidate = run.strip(" ,")
        if not candidate or len(candidate) > 200 or not re.search(r"\d", candidate):
            continue
        if _DATE_LIKE_RE.search(candidate):
            continue
        body = re.sub(r"^[+\-]\s*", "", candidate)
        has_operator = bool(re.search(r"[+\-*/%^]", body))
        has_function = bool(re.search(r"(?:sqrt|abs|round|min|max)\s*\(", body, re.IGNORECASE))
        if not (has_operator or has_function):
            continue
        try:
            safe_calculate(candidate)
        except ToolError:
            continue
        return candidate
    return None


def _extract_weather_city(question: str) -> str | None:
    cleaned = fold(question)
    for pattern in (
        r"请问|请帮我|帮我|查询|查一下|看看|告诉我|今天|明天|现在|当前|目前",
        r"天气|气温|温度|预报|情况|怎么样|如何|多少度|冷不冷|热不热|会下雨吗|下雨吗|吗|呢",
        r"\b(?:what's|what is|the|weather|in|for|today|tomorrow|please|how is)\b",
    ):
        cleaned = re.sub(pattern, " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"[^\w\u3400-\u4dbf\u4e00-\u9fff-]", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -_")
    if 1 <= len(cleaned) <= 24:
        return cleaned
    return None


def detect_direct_intent(question: str, tool_names: set[str]) -> dict[str, Any] | None:
    """Rule-based direct-tool intent used by the offline baseline.

    The generative path only treats this as a routing hint; it still lets the
    model choose the actual tool and arguments in the ReAct loop.
    """

    if "calculator" in tool_names:
        expression = _extract_arithmetic_expression(question)
        if expression:
            only_expression = not _CJK_RE.search(question) and "?" not in question and "？" not in question
            if _CALC_CUE_RE.search(question) or only_expression or "=" in question:
                return {"action": "calculator", "input": {"expression": expression}}
    if "current_time" in tool_names and _TIME_QUERY_RE.search(question):
        return {"action": "current_time", "input": {}}
    if "weather" in tool_names and ("天气" in question or re.search(r"\bweather\b", question, re.IGNORECASE)):
        city = _extract_weather_city(question)
        if city:
            return {"action": "weather", "input": {"city": city}}
    return None


def _format_context(hits: list[dict[str, Any]]) -> str:
    blocks: list[str] = []
    for number, hit in enumerate(hits, start=1):
        text = str(hit.get("text", ""))
        if len(text) > 900:
            text = text[:899] + "…"
        blocks.append(
            f"[{number}] 《{hit.get('title', '')}》 | {hit.get('heading', '')} | "
            f"{hit.get('source', '')}\n{text}"
        )
    return "\n\n".join(blocks)


def compose_extractive_answer(
    question: str, hits: list[dict[str, Any]]
) -> tuple[str, list[dict[str, Any]]]:
    """Select up to two source sentences and attach aligned citation markers."""

    if not hits:
        return "", []
    wanted = set(query_tokens(question))
    if not wanted:
        return "", []
    wants_quantity = bool(re.search(r"几天|多少|多久|几号|几点|几年|几次|多大|上限|标准|几", question))
    raw_candidates: list[tuple[int, int, str, set[str]]] = []
    # Normally only the top three hits feed the extractive answer.  A follow-up
    # such as “那病假呢？” can be different: the combined query keeps the old
    # topic at rank 1 while the new topic lands at rank 4.  If none of the top
    # three texts contain ANY content token of the current question, fall back
    # to the remaining retrieved hits.
    top_pool = hits[:3]
    top_tokens = set(
        tokenize(" ".join(f"{hit.get('title', '')} {hit.get('heading', '')} {hit.get('text', '')}" for hit in top_pool))
    )
    ranked_hits = list(enumerate(hits)) if not (wanted & top_tokens) else list(enumerate(top_pool))
    for hit_index, hit in ranked_hits:
        for sentence_index, sentence in enumerate(split_sentences(str(hit.get("text", "")))):
            snippet = sentence.strip()
            if len(snippet) < 3:
                continue
            tokens = tokenize(snippet)
            matched_tokens = {token for token in tokens if token in wanted}
            if not matched_tokens:
                continue
            raw_candidates.append((hit_index, sentence_index, snippet, matched_tokens))
    if not raw_candidates:
        return "", []
    # Weight matched tokens by how rare they are across candidate sentences.
    # Generic words such as 新员工/入职 appear in many onboarding sentences;
    # 开通/账号 appear only in the account-provisioning sentence and should
    # therefore carry more weight.
    document_frequency: dict[str, int] = {}
    for _hit_index, _sentence_index, _snippet, matched_tokens in raw_candidates:
        for token in matched_tokens:
            document_frequency[token] = document_frequency.get(token, 0) + 1
    candidate_count = len(raw_candidates)
    candidates: list[tuple[float, int, int, str, int]] = []
    for hit_index, sentence_index, snippet, matched_tokens in raw_candidates:
        unique_matched = len(matched_tokens)
        idf_score = sum(
            math.log((candidate_count + 1) / (document_frequency[token] + 0.5))
            for token in matched_tokens
        )
        # When the question asks for a number/amount, sentences containing a
        # quantity are preferred (helpful for “年假有几天？”).  Repeated
        # mentions alone do not get a bonus.
        quantity_bonus = 0.0
        if wants_quantity and re.search(
            r"\d|[一二两三四五六七八九十百千万]+(?:天|个|元|年|月|日|晚|次|小时|分钟|%)",
            snippet,
        ):
            quantity_bonus = 1.0
        score = (
            idf_score
            + quantity_bonus
            - 0.0005 * len(snippet)
            - 0.01 * hit_index
            - 0.03 * sentence_index
        )
        if len(snippet) < 6:
            score -= 0.5
        candidates.append((score, hit_index, sentence_index, snippet, unique_matched))
    candidates.sort(key=lambda item: (-item[0], item[1], item[2]))
    top_overlap = candidates[0][4]
    selected: list[tuple[float, int, int, str, int]] = []
    normalized_selected: list[str] = []
    for candidate in candidates:
        if len(selected) >= 2:
            break
        _score, _hit_index, _sentence_index, snippet, overlap = candidate
        normalized = re.sub(r"\s+", "", snippet)
        if not selected:
            selected.append(candidate)
            normalized_selected.append(normalized)
            continue
        if overlap < max(1, math.ceil(top_overlap * 0.6)):
            continue
        if any(normalized in other or other in normalized for other in normalized_selected):
            continue
        selected.append(candidate)
        normalized_selected.append(normalized)

    citations: list[dict[str, Any]] = []
    refs_by_chunk: dict[str, int] = {}
    lines: list[str] = []
    titles: list[str] = []
    for _score, hit_index, _sentence_index, snippet, _overlap in selected:
        hit = hits[hit_index]
        chunk_id = str(hit["chunk_id"])
        if chunk_id not in refs_by_chunk:
            ref = len(citations) + 1
            refs_by_chunk[chunk_id] = ref
            item = dict(hit)
            item["ref"] = ref
            citations.append(item)
            if hit.get("title") and hit["title"] not in titles:
                titles.append(str(hit["title"]))
        shown = snippet if len(snippet) <= 320 else snippet[:319].rstrip() + "…"
        lines.append(f"- {shown} [{refs_by_chunk[chunk_id]}]")
    if not citations:
        return "", []
    if len(titles) == 1:
        intro = f"根据《{titles[0]}》中的相关内容："
    else:
        intro = "根据知识库中的相关资料："
    return intro + "\n" + "\n".join(lines), citations


def _merge_evidence(
    hits: list[dict[str, Any]], citations: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    ref_by_chunk = {str(citation["chunk_id"]): citation.get("ref") for citation in citations}
    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    for hit in hits:
        item = dict(hit)
        item["ref"] = ref_by_chunk.get(str(hit["chunk_id"]))
        merged.append(item)
        seen.add(str(hit["chunk_id"]))
    for citation in citations:
        if str(citation["chunk_id"]) not in seen:
            merged.append(dict(citation))
            seen.add(str(citation["chunk_id"]))
    return merged


def _citations_from_evidence(
    evidence: list[dict[str, Any]], limit: int = 3
) -> list[dict[str, Any]]:
    citations: list[dict[str, Any]] = []
    seen: set[str] = set()
    for hit in evidence:
        chunk_id = str(hit.get("chunk_id", ""))
        if not chunk_id or chunk_id in seen:
            continue
        seen.add(chunk_id)
        item = dict(hit)
        item["ref"] = len(citations) + 1
        citations.append(item)
        if len(citations) >= limit:
            break
    return citations


def _now_label(timezone_name: str) -> str:
    try:
        now = datetime.now(ZoneInfo(timezone_name))
        return f"{now.strftime('%Y-%m-%d %H:%M')}（{timezone_name}，{now.strftime('%Z')}）"
    except (ZoneInfoNotFoundError, ValueError):
        return datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")


def _chat_assessment(label: str) -> dict[str, Any]:
    """Placeholder retrieval block for a pure small-talk turn."""

    return {
        "sufficient": False,
        "coverage": 0.0,
        "token_coverage": 0.0,
        "matched_units": 0,
        "query_units": 0,
        "matched": [],
        "missing": [],
        "missing_tokens": [],
        "reason": f"{label}，不检索知识库",
    }


_LIVE_QUERY_RE = re.compile(
    r"最新|实时|热搜|新闻|搜索一下|联网|查一下今天|帮我搜|"
    r"\b(?:latest|breaking news|search the web|real[ -]?time)\b",
    re.IGNORECASE,
)


class KnowledgeAgent:
    """Answer questions with RAG and a bounded ReAct tool loop."""

    def __init__(
        self,
        settings: Settings,
        kb: KnowledgeBase,
        memory: MemoryStore | None = None,
        llm: LLMProvider | None = None,
    ) -> None:
        self.settings = settings
        self.kb = kb
        self.memory = memory or MemoryStore(settings.memory_db)
        if llm is not None:
            self.llm: LLMProvider | None = llm
        elif settings.llm_provider != "extractive":
            self.llm = build_llm(settings)
        else:
            self.llm = None

    def answer(
        self,
        question: str,
        session_id: str | None = None,
        *,
        persist: bool = True,
        emit: Callable[[dict[str, Any]], None] | None = None,
        owner_id: str = "local",
    ) -> dict[str, Any]:
        if not isinstance(question, str):
            raise ValueError("问题必须是字符串")
        question = question.strip()
        if not question:
            raise ValueError("问题不能为空")
        if len(question) > 4000:
            raise ValueError("问题过长（最多 4000 个字符）")

        started = time.perf_counter()
        trace: list[dict[str, Any]] = []
        warnings: list[str] = []
        web_results: list[dict[str, Any]] = []
        timings = {"llm_ms": 0.0, "retrieval_ms": 0.0, "tool_ms": 0.0}

        def emit_event(event: dict[str, Any]) -> None:
            if emit is not None:
                try:
                    emit(event)
                except Exception:
                    pass

        def stage(name: str, status: str, label: str, detail: str = "") -> None:
            emit_event(
                {
                    "type": "stage",
                    "stage": name,
                    "status": status,
                    "label": label,
                    "detail": detail,
                }
            )

        def add_trace(
            kind: str,
            label: str,
            detail: str,
            duration_ms: float = 0.0,
            data: dict[str, Any] | None = None,
        ) -> None:
            entry: dict[str, Any] = {
                "step": len(trace) + 1,
                "kind": kind,
                "label": label,
                "detail": detail,
                "duration_ms": round(float(duration_ms), 2),
            }
            if data is not None:
                entry["data"] = data
            trace.append(entry)

        # ------------------------------------------------------- memory/context
        active_session_id: str | None = None
        previous_question: str | None = None
        history: list[dict[str, str]] = []
        if persist:
            active_session_id, _title = self.memory.ensure_session(
                session_id, question, owner_id=owner_id
            )
            previous_question = self.memory.last_user_question(
                active_session_id, owner_id=owner_id
            )
            history = self.memory.get_history(active_session_id, limit=8, owner_id=owner_id)
            resolved_query = rewrite_followup(question, previous_question)
            self.memory.add_message(active_session_id, "user", question)
        else:
            resolved_query = rewrite_followup(question, None)
        if resolved_query != question:
            add_trace(
                "follow_up",
                "补全追问",
                f"结合上一轮问题理解当前追问：{compact_excerpt(resolved_query, 100)}",
            )

        tool_evidence: list[dict[str, Any]] = []
        registry = build_tool_registry(self.settings, self.kb, evidence_sink=tool_evidence)
        direct_intent = detect_direct_intent(question, set(registry.names()))
        chat_intent = detect_chat_intent(question)
        chat_fast = direct_intent is None and chat_intent is not None
        general_llm_fast = (
            not chat_fast
            and self.llm is not None
            and direct_intent is None
            and is_general_conversation(question)
            and not (
                _LIVE_QUERY_RE.search(question)
                and ("web_search" in registry.names() or "weather" in registry.names())
            )
        )
        hits: list[dict[str, Any]] = []

        if chat_fast:
            # Greetings / thanks / "讲个笑话" / mood check-ins should never be
            # rejected with "insufficient evidence".
            assessment = _chat_assessment(str(chat_intent.get("label") or "日常对话"))
        elif general_llm_fast:
            # “李白是谁”这类明显与公司资料无关的问题直接交给通用模型，
            # 不先套一轮引用校验，避免把常识回答强行塞进公司引用格式。
            assessment = _chat_assessment(CHAT_INTENT_LABELS["general"])
        else:
            # ------------------------------------------------------- RAG first
            stage("retrieve", "start", "正在检索知识库", "BM25 + 向量 · RRF 融合")
            retrieval_started = time.perf_counter()
            hits = self.kb.search(resolved_query, top_k=self.settings.top_k)
            timings["retrieval_ms"] = (time.perf_counter() - retrieval_started) * 1000
            assessment = assess_evidence(resolved_query, hits)
            add_trace(
                "retrieve",
                "混合检索",
                f"召回 {len(hits)} 个片段；{assessment['reason']}",
                timings["retrieval_ms"],
                data={
                    "top_k": self.settings.top_k,
                    "returned": len(hits),
                    "coverage": assessment["coverage"],
                    "sufficient": assessment["sufficient"],
                    "matched_units": assessment["matched_units"],
                    "query_units": assessment["query_units"],
                },
            )
            stage("retrieve", "done", "检索完成", assessment["reason"])

        # ------------------------------------------------------------ finalisers
        def finish(
            answer: str,
            answer_mode: str,
            route: str,
            citations: list[dict[str, Any]] | None = None,
        ) -> dict[str, Any]:
            citations = citations or []
            evidence = _merge_evidence(hits, citations)
            total_ms = (time.perf_counter() - started) * 1000
            evidence_sufficient = answer_mode in {"extractive_rag", "llm_rag"} or (
                answer_mode == "extractive_fallback" and assessment["sufficient"]
            )
            result: dict[str, Any] = {
                "question": question,
                "session_id": active_session_id,
                "resolved_query": resolved_query,
                "answer": answer.strip(),
                "answer_mode": answer_mode,
                "route": route,
                "citations": citations,
                "evidence": evidence,
                "web_results": list(web_results),
                "retrieval": {
                    "coverage": assessment["coverage"],
                    "lexical_sufficient": assessment["sufficient"],
                    "sufficient": evidence_sufficient,
                    "reason": assessment["reason"],
                    "returned": len(hits),
                    "top_k": self.settings.top_k,
                },
                "trace": trace,
                "warnings": list(warnings),
                "created_at": utc_now_iso(),
                "timing_ms": {
                    "total": round(total_ms, 2),
                    "retrieval": round(timings["retrieval_ms"], 2),
                    "llm": round(timings["llm_ms"], 2),
                    "tool": round(timings["tool_ms"], 2),
                },
            }
            if persist and active_session_id:
                self.memory.add_message(active_session_id, "assistant", result["answer"], meta=result)
            return result

        def chat_answer(intent: dict[str, Any], *, general: bool = False) -> dict[str, Any]:
            """A warm normal-conversation path: offline templates or the LLM."""

            label = str(
                intent.get("label")
                or CHAT_INTENT_LABELS.get(str(intent.get("intent") or "general"), "日常对话")
            )
            if general:
                add_trace(
                    "intent",
                    "切换为日常对话",
                    f"知识库证据不足；判断为“{label}”，不按企业制度问题拒答",
                    data={"intent": "general"},
                )
            else:
                add_trace(
                    "intent",
                    "识别为日常对话",
                    f"{label}；轻松交流，不强制引用知识库",
                    data={"intent": str(intent.get("intent") or "chat")},
                )
            stage("chat", "start", "正在准备日常对话", f"{label} · {'一般话题' if general else '轻松交流'}")

            if self.llm is None:
                started_chat = time.perf_counter()
                reply = offline_chat_reply(intent, question)
                duration = (time.perf_counter() - started_chat) * 1000
                add_trace(
                    "answer",
                    "自然对话",
                    f"识别为“{label}”，由离线小对话引擎回应",
                    duration,
                )
                stage("chat", "done", "对话回复完成", "离线小对话引擎")
                return finish(reply, "offline_chat", "chat", [])

            messages: list[dict[str, str]] = [
                {"role": "system", "content": chat_system_prompt(general=general)}
            ]
            for message in history[-8:]:
                if message.get("role") in {"user", "assistant"}:
                    messages.append({"role": message["role"], "content": message["content"]})
            messages.append({"role": "user", "content": question})
            if str(intent.get("intent") or "") == "joke":
                reply = offline_chat_reply(intent, question)
                add_trace("answer", "讲个笑话", "小模型现编笑话容易冷场，这类固定请求直接用本地短笑话库")
                stage("chat", "done", "对话回复完成", "离线短笑话库")
                return finish(reply, "offline_chat", "chat", [])
            call_started = time.perf_counter()
            try:
                raw = self.llm.chat(messages, json_mode=False)
            except ProviderError as exc:
                call_ms = (time.perf_counter() - call_started) * 1000
                timings["llm_ms"] += call_ms
                warnings.append(f"对话模型调用失败，已回退离线小对话：{exc}")
                reply = offline_chat_reply(intent, question)
                add_trace(
                    "answer",
                    "自然对话",
                    f"对话模型不可用，已用离线回应（识别为“{label}”）",
                    call_ms,
                )
                stage("chat", "done", "对话回复完成", "离线小对话引擎（模型回退）")
                return finish(reply, "offline_chat", "chat", [])
            call_ms = (time.perf_counter() - call_started) * 1000
            timings["llm_ms"] += call_ms
            reply = raw.strip()
            if not reply:
                warnings.append("对话模型返回了空回复，已回退离线小对话")
                reply = offline_chat_reply(intent, question)
                add_trace(
                    "answer",
                    "自然对话",
                    f"对话模型返回为空，已用离线回应（识别为“{label}”）",
                    call_ms,
                )
                stage("chat", "done", "对话回复完成", "离线小对话引擎（模型回退）")
                return finish(reply, "offline_chat", "chat", [])
            if has_service_voice(reply):
                reply = offline_chat_reply(intent, question)
                add_trace(
                    "answer",
                    "自然对话",
                    f"对话模型回复偏客服腔，已换用离线短句（识别为“{label}”）",
                    call_ms,
                )
                stage("chat", "done", "对话回复完成", "离线短句（模型回复带客服腔）")
                return finish(reply, "offline_chat", "chat", [])
            reply = polish_chat_reply(reply)
            if not reply:
                reply = offline_chat_reply(intent, question)
                add_trace(
                    "answer",
                    "自然对话",
                    f"对话模型回复只有铺垫或为空，已换用离线短句（识别为“{label}”）",
                    call_ms,
                )
                stage("chat", "done", "对话回复完成", "离线短句（模型无实质内容）")
                return finish(reply, "offline_chat", "chat", [])
            add_trace(
                "answer",
                "日常对话",
                f"识别为“{label}”，由通用对话模型自然回复",
                call_ms,
            )
            stage("chat", "done", "对话回复完成", "生成式通用对话")
            return finish(reply, "llm_chat", "chat", [])

        def refuse(reason: str | None = None, mode: str = "insufficient", route: str = "insufficient") -> dict[str, Any]:
            add_trace(
                "answer",
                "证据不足，拒绝猜测",
                reason or "没有足够证据，未生成推断性结论",
            )
            stage("answer", "done", "未找到足够依据", reason or "已明确拒答，不编造内容")
            return finish(INSUFFICIENT_ANSWER, mode, route, [])

        def extractive_rag_answer(
            answer_mode: str = "extractive_rag", route: str = "rag"
        ) -> dict[str, Any]:
            stage("answer", "start", "正在整理带引用的回答", "离线：从证据中抽取原句")
            t0 = time.perf_counter()
            # Retrieval uses the resolved context, but sentence selection should
            # focus on what the user just asked (important for “那病假呢？”).
            answer, citations = compose_extractive_answer(question, hits)
            duration = (time.perf_counter() - t0) * 1000
            if not answer or not citations:
                return refuse("检索片段中没有可与问题对齐的原句，未生成回答", "insufficient")
            add_trace(
                "answer",
                "抽取式作答",
                f"从证据中选取原句，共引用 {len(citations)} 个片段",
                duration,
            )
            stage("answer", "done", "回答完成", f"引用 {len(citations)} 个片段")
            return finish(answer, answer_mode, route, citations)

        # -------------------------------------------------------------- tools
        def run_tool_step(
            action: str,
            arguments: dict[str, Any],
            reason: str = "",
            decision_ms: float = 0.0,
        ) -> tuple[bool, str, Any]:
            spec = registry.get(action)
            if spec is None:
                observation = (
                    f"未知工具：{action}。可用工具：{', '.join(registry.names())}，或使用 final。"
                )
                add_trace(
                    "warning",
                    "未知工具",
                    observation,
                    data={"tool": action, "input": arguments},
                )
                return False, observation, None
            stage(
                "tool",
                "start",
                f"正在调用：{spec.title}",
                compact_excerpt(json.dumps(arguments, ensure_ascii=False), 140),
            )
            tool_started = time.perf_counter()
            ok, observation, data = registry.call(action, arguments)
            duration = (time.perf_counter() - tool_started) * 1000
            timings["tool_ms"] += duration
            if action == "web_search" and ok and isinstance(data, dict):
                web_results[:] = list(data.get("results") or [])[:5]

            if not ok:
                detail = compact_excerpt(observation, 180)
            elif action == "calculator" and isinstance(data, dict):
                detail = f"{data.get('expression', '')} = {data.get('display', '')}"
            elif action == "current_time" and isinstance(data, dict):
                detail = (
                    f"{data.get('date', '')} {data.get('time', '')} "
                    f"（{data.get('weekday', '')}，{data.get('timezone', '')}）"
                )
            elif action == "web_search" and isinstance(data, dict):
                detail = f"检索“{data.get('query', '')}” → {len(data.get('results') or [])} 条结果"
            elif action == "weather" and isinstance(data, dict):
                detail = (
                    f"{data.get('city', '')}：{data.get('description', '')}，"
                    f"{data.get('temperature_c')}°C"
                )
            elif action == "local_search" and isinstance(data, dict):
                detail = f"检索“{data.get('query', '')}” → {len(data.get('hits') or [])} 个片段"
            elif action == "read_document" and isinstance(data, dict):
                detail = (
                    f"读取《{data.get('document', {}).get('title', '')}》"
                    f"第 {int(data.get('offset', 0)) + 1} 个片段起"
                )
            else:
                detail = compact_excerpt(observation, 160)

            add_trace(
                "action",
                f"工具 · {spec.title}",
                detail,
                duration + decision_ms,
                data={
                    "tool": action,
                    "input": arguments,
                    "reason": reason,
                    "ok": ok,
                    "observation": _truncate_observation(observation, 1500),
                },
            )
            stage(
                "tool",
                "done" if ok else "error",
                f"{spec.title}：{'完成' if ok else '失败'}",
                compact_excerpt(detail if ok else observation, 140),
            )
            return ok, observation, data

        def offline_tool_answer(intent: dict[str, Any]) -> dict[str, Any]:
            action = str(intent["action"])
            arguments = intent.get("input") or {}
            ok, observation, data = run_tool_step(
                action,
                arguments,
                reason="离线规则规划器识别到明确的工具需求",
            )
            if action == "calculator":
                if ok and isinstance(data, dict):
                    add_trace(
                        "answer",
                        "汇总计算结果",
                        f"算式 {data.get('expression', '')} 的结果为 {data.get('display', '')}",
                    )
                    return finish(
                        f"计算结果是 {data.get('display', '')}（算式：{data.get('expression', '')}）。",
                        "extractive_agent",
                        "agent",
                    )
                return finish(
                    f"计算工具执行失败：{compact_excerpt(observation, 220)}", "extractive_agent", "agent"
                )
            if action == "current_time":
                if ok and isinstance(data, dict):
                    add_trace(
                        "answer",
                        "汇总时间工具结果",
                        f"{data.get('date', '')} {data.get('time', '')} {data.get('weekday', '')}",
                    )
                    return finish(
                        f"当前时间是 {data.get('iso', '')}"
                        f"（{data.get('timezone', '')}，{data.get('weekday', '')}）。",
                        "extractive_agent",
                        "agent",
                    )
                return finish(f"时间工具执行失败：{compact_excerpt(observation, 220)}", "extractive_agent", "agent")
            if action == "weather":
                if ok and isinstance(data, dict):
                    description = data.get("description") or "天气状况未知"
                    add_trace("answer", "汇总天气工具结果", f"{data.get('city', '')} · {description}")
                    return finish(
                        f"{data.get('city', '')}当前天气：{description}，"
                        f"气温 {data.get('temperature_c')}°C，体感 {data.get('feels_like_c')}°C，"
                        f"湿度 {data.get('humidity_percent')}%，风速 {data.get('wind_kmph')} km/h。"
                        "数据来源：wttr.in。",
                        "extractive_agent",
                        "agent",
                    )
                return finish(f"天气工具执行失败：{compact_excerpt(observation, 220)}", "extractive_agent", "agent")
            return refuse("工具未能给出可用结果", "insufficient")

        def run_offline_flow(fallback_mode: bool = False) -> dict[str, Any]:
            if direct_intent is not None:
                return offline_tool_answer(direct_intent)
            if hits and assessment["sufficient"]:
                return extractive_rag_answer(
                    "extractive_fallback" if fallback_mode else "extractive_rag",
                    "rag_fallback" if fallback_mode else "rag",
                )
            if "web_search" in registry.names():
                ok, _observation, data = run_tool_step(
                    "web_search",
                    {"query": strip_question_filler(question) or question},
                    reason="本地知识库证据不足，回退到联网检索",
                )
                if ok and isinstance(data, dict) and data.get("results"):
                    results = list(data["results"])[:3]
                    lines = ["知识库中没有足够依据。联网检索到以下线索，请打开原文核对："]
                    for item in results:
                        title = item.get("title") or "未命名结果"
                        snippet = compact_excerpt(item.get("snippet") or "（无摘要）", 180)
                        lines.append(f"- {title}：{snippet}")
                        if item.get("url"):
                            lines.append(f"  {item['url']}")
                    add_trace(
                        "answer",
                        "汇总联网线索",
                        f"列出 {len(results)} 条检索结果，并提示用户核对原文",
                    )
                    return finish("\n".join(lines), "extractive_agent", "agent")
            if is_general_conversation(question):
                return chat_answer(
                    {"intent": "general", "label": CHAT_INTENT_LABELS["general"]},
                    general=True,
                )
            return refuse(assessment["reason"])

        # -------------------------------------------------------- LLM grounded RAG
        def try_grounded_llm() -> dict[str, Any] | None:
            if self.llm is None or not hits:
                return None
            stage("answer", "start", "正在基于检索证据生成回答", self.settings.llm_label)
            messages: list[dict[str, str]] = [{"role": "system", "content": _GROUNDED_SYSTEM}]
            for message in history[-6:]:
                if message.get("role") in {"user", "assistant"}:
                    messages.append({"role": message["role"], "content": message["content"]})
            messages.append(
                {
                    "role": "user",
                    "content": f"【资料】\n{_format_context(hits)}\n\n【用户问题】\n{question}",
                }
            )
            call_started = time.perf_counter()
            try:
                raw = self.llm.chat(messages, json_mode=False)
            finally:
                call_ms = (time.perf_counter() - call_started) * 1000
                timings["llm_ms"] += call_ms
            stage("answer", "done", "模型作答完成", "正在校验引用编号")
            normalized = re.sub(r"[\s`*_\"']", "", raw).upper()
            if normalized == "INSUFFICIENT":
                add_trace(
                    "model",
                    "模型判定资料不足",
                    "生成式模型未从召回片段中得到可靠依据",
                    call_ms,
                    data={"result": "INSUFFICIENT"},
                )
                return {"route": "insufficient"}
            refs = [int(match) for match in re.findall(r"\[(\d+)\]", raw)]
            if not refs:
                raise GroundedAnswerRejected("模型回答没有引用编号，未采用")
            if any(ref < 1 or ref > len(hits) for ref in refs):
                raise GroundedAnswerRejected("模型回答引用了不存在的资料编号，未采用")
            seen: set[int] = set()
            citations: list[dict[str, Any]] = []
            for ref in sorted(set(refs)):
                item = dict(hits[ref - 1])
                item["ref"] = ref
                citations.append(item)
                seen.add(ref)
            add_trace(
                "answer",
                "生成式 RAG 作答",
                f"模型回答通过本地引用校验，引用 {len(citations)} 个片段",
                call_ms,
                data={"cited_refs": sorted(seen)},
            )
            return finish(raw, "llm_rag", "rag", citations)

        # --------------------------------------------------------------- LLM ReAct
        def run_llm_react() -> dict[str, Any]:
            if self.llm is None:
                return run_offline_flow(fallback_mode=True)
            tool_lines = []
            for spec in registry.all():
                tool_lines.append(
                    f"- {spec.name}（{spec.title}）：{spec.description}\n"
                    f"  参数 JSON Schema：{json.dumps(spec.input_schema, ensure_ascii=False)}"
                )
            system_prompt = (
                "你是“知源”的知识型 Agent。请先判断已有信息是否足够，再选择下一步："
                "调用一个工具，或给出最终答案。\n\n"
                "可用工具：\n"
                + "\n".join(tool_lines)
                + f"\n\n当前时间：{_now_label(self.settings.timezone)}。\n\n"
                "只输出一个 JSON 对象，不要输出 Markdown 代码块或额外说明。两种格式：\n"
                '{"reason":"一句简短的决策摘要（不要长篇推理）","action":"工具名","input":{...}}\n'
                '{"reason":"一句简短的决策摘要","action":"final","input":{"answer":"最终回答"}}\n\n'
                "规则：\n"
                "1. 初始知识库检索的证据不足，或用户明确要求实时信息、计算时，选择合适工具。\n"
                f"2. 最多调用 {self.settings.max_steps} 步；每轮工具结果会以【观察】返回。\n"
                "3. 不得编造事实、来源、URL 或工具结果。无法可靠回答时，在 final 中明确说明不足之处。\n"
                "4. final 的 answer 使用与用户相同的语言，简洁、直接，并尽量注明文档名或 URL。\n"
            )
            messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
            for message in history[-4:]:
                if message.get("role") in {"user", "assistant"}:
                    messages.append({"role": message["role"], "content": message["content"]})
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"用户问题：{question}\n\n"
                        f"初始知识库检索结果：{assessment['reason']}。"
                        "请决定调用工具，或直接给出有依据的 final 回答。"
                    ),
                }
            )

            format_errors = 0
            for step in range(1, self.settings.max_steps + 1):
                stage("plan", "start", f"Agent 第 {step} 步：模型规划", "ReAct：选择工具或作答")
                call_started = time.perf_counter()
                try:
                    raw = self.llm.chat(messages, json_mode=True)
                finally:
                    call_ms = (time.perf_counter() - call_started) * 1000
                    timings["llm_ms"] += call_ms
                try:
                    parsed = parse_react_json(raw)
                except ValueError as exc:
                    format_errors += 1
                    add_trace(
                        "warning",
                        f"第 {step} 步输出格式错误",
                        str(exc),
                        call_ms,
                        data={"raw": raw[:500]},
                    )
                    if format_errors >= 2:
                        break
                    messages.append({"role": "assistant", "content": raw[:2000]})
                    messages.append(
                        {
                            "role": "user",
                            "content": "格式错误。请只输出一个合法 JSON 对象，action 必须是可用工具名或 final。",
                        }
                    )
                    continue
                format_errors = 0
                action = str(parsed.get("action") or "").strip()
                reason = str(parsed.get("reason") or "").strip()[:240]
                raw_input = parsed.get("input", {})

                if action in {"final", "final_answer"}:
                    if isinstance(raw_input, dict):
                        final_answer = str(raw_input.get("answer") or raw_input.get("text") or "").strip()
                    elif isinstance(raw_input, str):
                        final_answer = raw_input.strip()
                    else:
                        final_answer = ""
                    if not final_answer:
                        format_errors += 1
                        add_trace(
                            "warning",
                            f"第 {step} 步 final 缺少 answer",
                            "final 的 input.answer 必须是非空字符串",
                            call_ms,
                        )
                        if format_errors >= 2:
                            break
                        messages.append({"role": "assistant", "content": raw[:2000]})
                        messages.append(
                            {
                                "role": "user",
                                "content": "final 格式错误：请输出 {\"action\":\"final\",\"input\":{\"answer\":\"...\"}}。",
                            }
                        )
                        continue
                    citations = _citations_from_evidence(tool_evidence)
                    if citations and not re.search(r"\[\d+\]", final_answer):
                        refs_text = "\n".join(
                            f"- [{citation['ref']}] 《{citation.get('title', '')}》 · {citation.get('heading', '')}"
                            for citation in citations
                        )
                        final_answer += "\n\n参考资料（来自工具检索）：\n" + refs_text
                    stage("plan", "done", f"Agent 第 {step} 步：给出最终回答", reason or "final")
                    add_trace(
                        "answer",
                        "Agent 汇总回答",
                        reason or f"在第 {step} 步调用 final",
                        call_ms,
                    )
                    return finish(final_answer, "llm_agent", "agent", citations)

                stage("plan", "done", f"Agent 第 {step} 步：选择 {action}", reason or "调用工具")
                unknown = registry.get(action) is None
                ok, observation, _data = run_tool_step(
                    action,
                    raw_input if isinstance(raw_input, dict) else {},
                    reason=reason,
                    decision_ms=call_ms,
                )
                if unknown:
                    observation += f"\n可用工具：{', '.join(registry.names())}，或使用 final。"
                messages.append({"role": "assistant", "content": raw[:4000]})
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"【观察】\n{_truncate_observation(observation)}\n\n"
                            "请继续：调用一个工具，或使用 final 给出最终回答。"
                        ),
                    }
                )

            answer_text = (
                "已达到最大推理步数，仍没有足够依据形成可靠结论。"
                "建议补充资料，或把问题拆成更具体的子问题后再试。"
            )
            warnings.append("Agent 未在最大步数内形成最终回答或连续输出格式错误")
            stage("plan", "done", "已达到最大步数", "未形成可靠结论")
            add_trace(
                "answer",
                "停止推理",
                "达到最大步数或连续输出格式错误，未生成未经验证的答案",
            )
            return finish(answer_text, "max_steps", "max_steps")

        # --------------------------------------------------------------- routing
        if chat_fast:
            # Greeting / thanks / mood / joke / everyday small talk.  With an
            # LLM this becomes open-ended conversation; offline mode uses warm
            # deterministic replies instead of demanding a citation.
            return chat_answer(chat_intent, general=False)

        if general_llm_fast:
            return chat_answer(
                {"intent": "general", "label": CHAT_INTENT_LABELS["general"]},
                general=True,
            )

        if self.llm is None:
            return run_offline_flow(fallback_mode=False)

        llm_working = True
        grounded: dict[str, Any] | None = None
        if direct_intent is None and hits:
            try:
                grounded = try_grounded_llm()
                if grounded is not None and grounded.get("route") != "insufficient":
                    return grounded
            except GroundedAnswerRejected as exc:
                warnings.append(f"模型回答未通过本地引用校验，已回退离线模式：{exc}")
                llm_working = False
            except ProviderError as exc:
                warnings.append(f"模型服务调用失败，已回退离线模式：{exc}")
                llm_working = False

        if (
            llm_working
            and grounded is not None
            and grounded.get("route") == "insufficient"
            and direct_intent is None
        ):
            # The grounded model already read the top hits and said the facts
            # are not there.  Re-running local_search in a ReAct loop usually
            # repeats the same snippets (and is very slow on CPU models).  Only
            # continue to tools when the question actually calls for a
            # calculator/time/live lookup or such tools are enabled.
            tool_affordance = (
                bool(_CALC_CUE_RE.search(question))
                or bool(_TIME_QUERY_RE.search(question))
                or any(name in registry.names() for name in ("web_search", "weather"))
            )
            if not tool_affordance:
                return refuse("模型也判定手头资料里没有能回答这个问题的内容")

        if (
            llm_working
            and direct_intent is None
            and is_general_conversation(question)
            and not (
                _LIVE_QUERY_RE.search(question)
                and ("web_search" in registry.names() or "weather" in registry.names())
            )
        ):
            # Not an internal-policy question and not a live-tools request:
            # answer like a normal assistant rather than refusing for lack of
            # company evidence or forcing a tool loop.
            return chat_answer(
                {"intent": "general", "label": CHAT_INTENT_LABELS["general"]},
                general=True,
            )

        if llm_working:
            try:
                return run_llm_react()
            except ProviderError as exc:
                warnings.append(f"模型服务调用失败，已回退离线模式：{exc}")
        return run_offline_flow(fallback_mode=True)
