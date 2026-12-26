"""Lightweight query canonicalisation for the offline lexical baseline.

No model is needed here.  The rules cover three sources of paraphrase mismatch:

1. common synonyms (年休假 → 年假, 口令 → 密码, annual leave → 年假);
2. colloquial question forms (住酒店一晚最多能报多少钱);
3. Chinese numerals before units (一年 ↔ 1 年, 三十天 ↔ 30 天).

This is intentionally an inspectable rule layer, not a claim of general
semantic understanding.  A real embedding model or LLM is still the right next
step for arbitrary paraphrases; see docs/LEARNING_GUIDE.md.
"""

from __future__ import annotations

import re
import unicodedata

_CN_DIGITS = {
    "零": 0,
    "〇": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}
_CN_NUMBER_RE = re.compile(r"^[零〇一二两三四五六七八九十百]+$")
_CN_UNIT_RE = re.compile(
    r"([零〇一二两三四五六七八九十百]+)\s*"
    r"(个工作日|个月|小时|分钟|天|日|号|年|月|周|星期|晚|次|个|元|块|分|%|％)"
)


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKC", text).lower()


def _cn_to_int(value: str) -> int | None:
    if not value or not _CN_NUMBER_RE.fullmatch(value):
        return None
    total = 0
    current = 0
    for char in value:
        if char in _CN_DIGITS:
            current = _CN_DIGITS[char]
        elif char == "十":
            if current == 0:
                current = 1
            total += current * 10
            current = 0
        elif char == "百":
            if current == 0:
                current = 1
            total += current * 100
            current = 0
        else:
            return None
    return total + current


def normalize_numeric_units(text: str) -> str:
    """Convert Chinese numerals directly before units: 一年 → 1年."""

    def replace(match: re.Match[str]) -> str:
        number = _cn_to_int(match.group(1))
        if number is None:
            return match.group(0)
        return f"{number}{match.group(2)}"

    return _CN_UNIT_RE.sub(replace, text)


# Applied in order, before phrase synonyms.  Patterns target conversational
# phrasings while keeping the content-bearing words.
_QUERY_PATTERNS: tuple[tuple[str, str], ...] = (
    # “最多能报多少钱 / 可以报销多少” → “报销上限”
    (r"(?:最多|最高)?(?:能|可以|可)?报(?:销)?(?:多少|几)(?:钱|块)?", "报销上限"),
    # “怎么报” as a verb, without corrupting the already-canonical “怎么报销”.
    (r"(?:怎么|咋|如何)报(?!销)", "怎么报销"),
    # “晚到 / 迟到怎么算 / 会被扣钱吗” → “迟到怎么处理”
    (
        r"(?:上班)?(?:晚到|迟到)(?:了)?(?:会被|会不会|要|会)?"
        r"(?:怎么算|咋算|怎么罚|如何处罚|怎么处理|如何处理|扣钱吗|被扣钱吗|被罚吗)",
        "迟到怎么处理",
    ),
    # Generic “会被扣钱吗” for other policy matters.
    (r"(?:会被|会不会|要|会)?扣(?:钱|工资|薪资|薪)(?:吗|么)?", "怎么处理"),
    # “要干满多久才能休年假” → “入职满年假”
    (
        r"(?:要)?(?:做|干|工作)满(?:多久|多长时间|几年|多少年)(?:才)?(?:能)?(?:休|请|享受)?",
        "入职满",
    ),
    # “病假是带薪的吗” → “带薪病假”
    (r"病假(?:是|是不是)?带薪(?:的)?", "带薪病假"),
    (r"年假(?:是|是不是)?带薪(?:的)?", "带薪年假"),
    # Threshold asks such as “达到多少钱” should keep “达到” but not a bare 元.
    (r"(达到|满|超过)(?:多少元|多少钱|几元)(?:以上)?", r"\1"),
    # “就要货比三家 / 要三家比价” → “比价”
    (r"(?:就)?要(?:货比三家|三家比价|比价)", "比价"),
    # Time-of-day chit-chat inside policy questions: remove the trailing verb too.
    (r"(?:通常|一般|大概|大约|平时)?(?:是)?(?:在)?什么时候(?:开|举行|召开|进行|开始)?", "何时"),
    # “请年假要提前几天” style is handled by filler removal; this one
    # normalises “多少钱” to “多少元” so the unit survives filler removal.
    (r"(?:多少|几)(?:钱|块)", "多少元"),
    (r"咋办|怎么办|咋整", "怎么办"),
)


# Longest aliases are applied first.  ASCII aliases get word boundaries so
# "annual leave" is replaced but a substring of another English word is not.
_PHRASE_ALIASES: tuple[tuple[str, str], ...] = (
    # leave / attendance
    ("带薪年休假", "年假"),
    ("带薪年假", "年假"),
    ("年休假", "年假"),
    ("annual leave", "年假"),
    ("sick leave", "病假"),
    ("晚到", "迟到"),
    ("迟到早退", "迟到"),
    ("提前下班", "早退"),
    ("早走", "早退"),
    ("没休完", "未休完"),
    ("没有休完", "未休完"),
    ("没用完", "未休完"),
    ("折现", "折算为现金"),
    ("换成钱", "折算为现金"),
    ("忘打卡", "忘记打卡"),
    ("漏打卡", "忘记打卡"),
    # travel / expenses
    ("酒店费用", "住宿费"),
    ("酒店费", "住宿费"),
    ("住宿费用", "住宿费"),
    ("住酒店", "住宿"),
    ("酒店住宿", "住宿"),
    ("一晚上", "每晚"),
    ("一晚", "每晚"),
    ("一宿", "每晚"),
    ("住宿费标准", "住宿费上限"),
    ("住宿标准", "住宿费上限"),
    ("最高限额", "上限"),
    ("最高标准", "上限"),
    ("封顶", "上限"),
    ("报账", "报销"),
    ("报销费用", "报销"),
    ("travel reimbursement", "报销"),
    ("expense reimbursement", "报销"),
    ("business trip", "出差"),
    ("坐飞机出差", "出差"),
    ("乘飞机出差", "出差"),
    ("坐高铁出差", "出差"),
    ("乘高铁出差", "出差"),
    ("饭补", "餐补"),
    ("伙食补贴", "餐补"),
    ("餐饮补贴", "餐补"),
    ("餐费补贴", "餐补"),
    ("出差吃饭补贴", "出差餐补"),
    ("交上去", "提交"),
    ("报销单", "报销申请"),
    # work arrangements / people
    ("居家办公", "远程办公"),
    ("在家办公", "远程办公"),
    ("远程工作", "远程办公"),
    ("work from home", "远程办公"),
    ("remote work", "远程办公"),
    ("新入职员工", "新员工"),
    ("入职新人", "新员工"),
    ("新同事", "新员工"),
    ("新人", "新员工"),
    ("报到", "入职"),
    ("成为正式员工", "转正"),
    ("正式转正", "转正"),
    ("试用阶段", "试用期"),
    ("probation", "试用期"),
    ("onboarding", "入职"),
    ("访问学者", "访客"),
    ("外来人员", "访客"),
    ("外来访客", "访客"),
    ("来宾", "访客"),
    ("visitor", "访客"),
    ("辞职", "离职"),
    ("辞退", "离职"),
    # procurement / security / projects
    ("货比三家", "比价"),
    ("询价比较", "比价"),
    ("三家报价", "三家比价"),
    ("three quotes", "三家比价"),
    ("three bids", "三家比价"),
    ("购买物品", "采购"),
    ("采买", "采购"),
    ("买东西", "采购"),
    ("procurement", "采购"),
    ("登录密码", "密码"),
    ("账号密码", "密码"),
    ("口令", "密码"),
    ("泄漏", "泄露"),
    ("外泄", "泄露"),
    ("第一反应", ""),
    ("第一时间", "立即"),
    ("password leak", "密码泄露"),
    ("password leaked", "密码泄露"),
    ("password", "密码"),
    ("上班迟到", "迟到"),
    ("下班早走", "早退"),
    ("全员大会", "全员会"),
    ("全体大会", "全员会"),
    ("季度大会", "季度全员会"),
    ("townhall", "全员会"),
    ("项目做完", "项目结项"),
    ("项目完工", "项目结项"),
    ("项目收尾", "项目结项"),
    ("开工", "立项"),
    ("做完以后", "结项后"),
    ("写总结", "复盘"),
    ("总结会", "复盘"),
    ("开会", "会议"),
    ("培训课程", "培训"),
    ("学习课程", "培训"),
    ("外部学习", "外部培训"),
    ("入职培训", "新员工必修培训"),
    ("新人培训", "新员工必修培训"),
    ("必修课", "必修培训"),
    ("培训截止", "完成时限"),
    ("截止时间", "完成时限"),
    ("完成时间", "完成时限"),
    ("吃住", "住宿"),
    ("late arrival", "迟到"),
    ("annual leave", "年假"),
)


def _compile_alias(alias: str, canonical: str) -> tuple[re.Pattern[str], str]:
    escaped = re.escape(alias)
    if re.fullmatch(r"[a-z0-9 ]+", alias):
        pattern = re.compile(rf"(?<![a-z0-9]){escaped}(?![a-z0-9])")
    else:
        pattern = re.compile(escaped)
    return pattern, canonical


_ALIAS_RULES = [
    _compile_alias(alias, canonical)
    for alias, canonical in sorted(_PHRASE_ALIASES, key=lambda item: len(item[0]), reverse=True)
]
_PATTERN_RULES = [(re.compile(pattern), replacement) for pattern, replacement in _QUERY_PATTERNS]


def normalize_query(text: str) -> str:
    """Canonicalise a query for retrieval, evidence coverage and extraction."""

    normalized = _fold(text)
    for pattern, replacement in _PATTERN_RULES:
        normalized = pattern.sub(replacement, normalized)
    for pattern, replacement in _ALIAS_RULES:
        normalized = pattern.sub(replacement, normalized)
    normalized = normalize_numeric_units(normalized)
    return re.sub(r"\s+", " ", normalized).strip()


def normalize_search_text(text: str) -> str:
    """Normalise indexed text: numeric units only, never synonyms."""

    return normalize_numeric_units(_fold(text))
