"""Text normalisation, tokenisation and sentence helpers.

Chinese text is indexed with character bigrams (no jieba dependency), while
English text is word-tokenised with a small stop-word list.  The same tokenizer
is shared by BM25 and the hashing embedding baseline so their behaviour is easy
to compare while studying.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from pathlib import Path
from typing import Iterable

from .query_normalize import normalize_query, normalize_search_text

CJK_RANGE = "\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
_TOKEN_RE = re.compile(rf"[{CJK_RANGE}]+|[a-z0-9]+(?:[._'-][a-z0-9]+)*")
_CJK_RE = re.compile(rf"[{CJK_RANGE}]")
_MD_HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
_BULLET_RE = re.compile(r"^\s*(?:[-*•·]|\d+[.)、])\s+")

EN_STOPWORDS = frozenset(
    """
    a an and are as at be been being by can could did do does for from had has
    have he her here him his how i if in into is it its may me might more most
    my no not of on one only or other our out over please she should so some
    such than that the their them then there these they this those through to
    too under up us very was we were what when where which who why will with
    would you your
    """.split()
)


def clean_document(text: str) -> str:
    """Normalise line endings and whitespace without changing visible wording."""

    text = text.replace("\ufeff", "").replace("\u200b", "").replace("\xa0", " ")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in text.split("\n")]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def fold(text: str) -> str:
    """Case-fold and compatibility-normalise text for search only."""

    return unicodedata.normalize("NFKC", text).lower()


def is_cjk_text(segment: str) -> bool:
    return bool(_CJK_RE.search(segment))


def tokenize(text: str, drop_stopwords: bool = True) -> list[str]:
    """Tokenise mixed Chinese/English text.

    CJK runs become overlapping bigrams (or a single character when the run is
    one character long).  Latin words and numbers are lower-cased and common
    English stop words are removed for both documents and queries.
    """

    folded = normalize_search_text(text)
    tokens: list[str] = []
    for match in _TOKEN_RE.finditer(folded):
        segment = match.group(0)
        if _CJK_RE.search(segment):
            if len(segment) == 1:
                tokens.append(segment)
            else:
                tokens.extend(segment[i : i + 2] for i in range(len(segment) - 1))
        else:
            word = segment.strip("._'-")
            if word and not (drop_stopwords and word in EN_STOPWORDS):
                tokens.append(word)
    return tokens


_ZH_QUESTION_PATTERNS = (
    r"请问(?:一下)?",
    r"请(?:帮我|问)",
    r"帮我(?:查询|查|看看|看一下|找一下)?",
    r"(?:查询|查|搜索|找)一下",
    r"告诉我",
    r"我想知道|想知道",
    r"是什么|是多少|是啥|是谁|在哪里|在哪儿|什么时候|什么时间",
    r"有哪些(?:要求|规定|标准|流程|条件)?",
    r"有什么(?:要求|规定|标准|流程|条件)?",
    r"是怎样|是怎样的|怎么样|怎么办|怎么办理|怎么做|怎么|如何|为什么|为何",
    r"多少|多久|几天|几年|几次|几个|几步|哪些|哪个|哪里|哪儿|什么",
    r"是否|是不是|能不能|可不可以|可以吗",
    r"可以|能够",
    r"通常|一般|平常|平时|应该|应当|何时",
    r"吗|呢|呀|啊",
)
_EN_QUESTION_PATTERNS = (
    r"\b(?:please|tell me|i want to know|can you|could you|what is|what are|"
    r"how many|how much|how do i|how to|when is|where is|who is|which)\b",
    r"\b(?:the|a|an|of|for|to|in|on|at|is|are|do|does|did|can|could|should|"
    r"about|my|our)\b",
)


def strip_question_filler(text: str) -> str:
    """Remove interrogative boilerplate so retrieval focuses on content words."""

    focused = normalize_query(text)
    # Strip polite lead-ins such as “你好，请问…” / “谢谢你，…” but only at the
    # start, so a policy question about a “感谢信模板” is not damaged.
    focused = re.sub(
        r"^\s*(?:(?:你好|您好|嗨|哈喽|谢谢(?:你|您)?|感谢(?:你|您)?|多谢(?:你|您)?|"
        r"麻烦(?:你|您)?|劳驾|打扰一下)[，,、!！\s]*)+",
        "",
        focused,
    )
    for pattern in _ZH_QUESTION_PATTERNS:
        focused = re.sub(pattern, " ", focused)
    for pattern in _EN_QUESTION_PATTERNS:
        focused = re.sub(pattern, " ", focused)
    focused = re.sub(r"[?？!！。，,、；;：:\"'“”‘’（）()\[\]【】]", " ", focused)
    focused = re.sub(r"^\s*(?:那么|那|如果|要是|假如|还有|另外)\s*", "", focused)
    focused = re.sub(r"^\s*(?:then|and|what about)\b\s*", "", focused)
    focused = re.sub(r"(?:^|\s)(?:的|了|有|是|为|和|与|及)(?=\s|$)", " ", focused)
    focused = re.sub(r"(?:的|了|有|是|为)$", "", focused.strip())
    focused = re.sub(r"\s+", " ", focused).strip()
    # Fillers removed between Chinese words leave a space (“迟到 处理”).
    # Close those gaps so CJK bigrams can cross the former filler position.
    focused = re.sub(rf"(?<=[{CJK_RANGE}])\s+(?=[{CJK_RANGE}])", "", focused)
    return focused or fold(text).strip()


def query_tokens(text: str) -> list[str]:
    """Tokenise the content-bearing part of a question."""

    focused = strip_question_filler(text)
    tokens = tokenize(focused)
    return tokens or tokenize(text)


def split_sentences(text: str) -> list[str]:
    """Split a passage into displayable, citation-sized sentence units."""

    # Join soft-wrapped lines (PDF extraction and Markdown paragraphs often
    # contain them) before splitting on sentence punctuation.  List bullets and
    # table rows stay separate so their individual facts remain selectable.
    logical_lines: list[dict[str, object]] = []
    for raw_line in text.replace("\r\n", "\n").split("\n"):
        cleaned_raw = re.sub(r"[ \t]+", " ", raw_line).strip()
        if not cleaned_raw:
            continue
        is_bullet = bool(_BULLET_RE.match(raw_line))
        is_heading = bool(re.match(r"^#{1,6}\s+", cleaned_raw))
        is_table = cleaned_raw.startswith("|") or " | " in cleaned_raw
        stripped = _BULLET_RE.sub("", cleaned_raw).strip()
        if not stripped:
            continue
        separate = is_bullet or is_heading or is_table
        if logical_lines and not separate and not logical_lines[-1]["separate"]:
            previous = str(logical_lines[-1]["text"])
            if previous and not _ends_with_strong_punctuation(previous):
                separator = (
                    " "
                    if re.search(r"[A-Za-z0-9]$", previous) and re.match(r"[A-Za-z0-9]", stripped)
                    else ""
                )
                logical_lines[-1]["text"] = previous + separator + stripped
                continue
        logical_lines.append({"text": stripped, "separate": separate})

    units: list[str] = []
    for entry in logical_lines:
        line = str(entry["text"])
        # Chinese full stops / question marks / semicolons are strong breaks.
        parts = [p.strip() for p in re.split(r"(?<=[。！？；!?;])", line) if p.strip()]
        for part in parts:
            # English full stops followed by whitespace are also safe breaks.
            for sub in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", part):
                sub = sub.strip()
                if sub:
                    units.append(sub)
    return units


_CLOSING_PUNCTUATION = "”’\"')）]】》」』"


def _ends_with_strong_punctuation(text: str) -> bool:
    stripped = text.rstrip().rstrip(_CLOSING_PUNCTUATION)
    return bool(stripped) and stripped[-1] in "。！？；：!?;:."


def compact_excerpt(text: str, limit: int = 220) -> str:
    """Collapse whitespace and cut a snippet at a readable length."""

    compact = re.sub(r"\s+", " ", text).strip()
    if len(compact) <= limit:
        return compact
    return compact[: max(1, limit - 1)].rstrip(" ，,。；;") + "…"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def stable_short_id(prefix: str, *parts: str, length: int = 10) -> str:
    payload = "\x1f".join(parts).encode("utf-8")
    return f"{prefix}{hashlib.sha1(payload).hexdigest()[:length]}"


def unique_in_order(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result


_FOLLOWUP_CUES = (
    "那",
    "这",
    "它",
    "其",
    "上述",
    "前面",
    "刚才",
    "还有",
    "另外",
    "如果",
    "要是",
    "then",
    "what about",
    "and ",
    "it ",
    "that ",
)


def is_followup_question(question: str) -> bool:
    """Conservative heuristic used only by the offline reference mode."""

    q = fold(question).strip()
    if not q or len(q) > 36:
        return False
    if q.startswith(_FOLLOWUP_CUES):
        return True
    if q.endswith("呢") or q.endswith("呢?") or q.endswith("呢？"):
        return True
    if re.search(r"\b(?:it|its|that|those|them|this|they)\b", q):
        return True
    return False


def rewrite_followup(question: str, previous_question: str | None) -> str:
    """Attach an elliptical follow-up to the preceding user question."""

    if previous_question and is_followup_question(question):
        return f"{previous_question} {question}"
    return question


def md_heading(line: str) -> tuple[int, str] | None:
    match = _MD_HEADING_RE.match(line.rstrip("\n"))
    if not match:
        return None
    return len(match.group(1)), match.group(2).strip()
