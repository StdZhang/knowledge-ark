"""Natural small-talk routing and warm, deterministic offline replies.

Policy questions still go through RAG.  Greetings, thanks, mood check-ins,
jokes and everyday questions are routed to a conversational path instead of
being rejected as "insufficient evidence".  With a real LLM configured, that
path becomes genuinely open-ended; the offline templates keep the product
pleasant even without downloading a model.
"""

from __future__ import annotations

import re
from typing import Any

from .text import fold

CHAT_INTENT_LABELS = {
    "greeting": "日常问候",
    "thanks": "表达感谢",
    "goodbye": "道别",
    "wellbeing": "关心近况",
    "identity": "询问身份与能力",
    "joke": "想听笑话",
    "mood": "情绪倾诉",
    "encourage": "需要鼓励",
    "food": "吃喝建议",
    "leisure": "休闲安排",
    "name_intro": "自我介绍",
    "chat": "想聊聊天",
    "general": "日常话题",
}

_PUNCT_RE = re.compile(r"[\s!！。.~～，,、?？…]+")
_GREETING_RE = re.compile(
    r"^(?:你好|您好|嗨|哈喽|hello|hi|hey|早上好|上午好|中午好|下午好|晚上好|早安|"
    r"在吗|在么|在嘛)(?:呀|啊|哦|呢|啦)?$",
    re.IGNORECASE,
)
_GOODBYE_RE = re.compile(
    r"^(?:再见|拜拜|回见|下次见|先这样|我先走了|先走了|晚安|bye|goodbye|see you|see ya)"
    r"(?:啦|了|呀|哦)?$",
    re.IGNORECASE,
)
_THANKS_RE = re.compile(
    r"^(?:非常|太|很|真的)?(?:谢谢|感谢|多谢|谢了)(?:你|您)?(?:啦|了|呀|哦)?(?:的)?"
    r"(?:帮助|帮忙|解答|回复|支持)?$|^(?:thanks|thank you|thx|appreciate it)(?: a lot)?$|^辛苦了$",
    re.IGNORECASE,
)
_WELLBEING_RE = re.compile(
    r"^(?:你好吗|你最近怎么样|最近怎么样|最近好吗|你还好吗|在干嘛|你在干嘛|干嘛呢|"
    r"忙吗|你忙吗|还能聊吗|吃了吗|你吃饭了吗|how are you|how's it going|what's up|whats up)"
    r"(?:呀|啊|呢|吗)?$",
    re.IGNORECASE,
)
_IDENTITY_RE = re.compile(
    r"^(?:你是谁|你叫什么(?:名字)?|介绍一下你自己|你是什么(?:ai|模型|助手)?|"
    r"你能做什么|你会什么|你能帮我什么|你能干嘛|你能干什么|怎么用你|怎么使用你|帮助|help|"
    r"who are you|what can you do)(?:呀|啊|呢)?$",
    re.IGNORECASE,
)
_JOKE_RE = re.compile(
    r"(?:讲|说|来)(?:个|一个|点|段)?笑话|逗我笑|来个段子|讲个段子|说个段子|tell me a joke|joke",
    re.IGNORECASE,
)
_MOOD_RE = re.compile(
    r"心情不好|心情很差|不开心|好难过|难过|伤心|好累|太累|累死|有点累|很累|累了|心累|疲惫|压力好大|压力大|"
    r"好焦虑|焦虑|烦死|好烦|很烦|崩溃|失眠|失恋|想哭|沮丧|委屈|好失败|emo|"
    r"i'm sad|i am sad|i'm tired|i am tired|i'm stressed|i am stressed",
    re.IGNORECASE,
)
_PERSONAL_ADVICE_RE = re.compile(
    r"(?:怎么|如何)(?:拒绝|开口|跟老板|跟经理|跟领导说|提出辞职|提加薪|沟通)|"
    r"要不要(?:辞职|跳槽)|不想加班|加班好累|老板让我.{0,12}我该|领导让我.{0,12}我该"
)
_ENCOURAGE_RE = re.compile(
    r"^(?:夸夸我|鼓励我|给我鼓励|给我打打气|给我加油|安慰我|抱抱我|给我点鼓励|夸奖我)"
    r"(?:呀|啊|吧|一下)?$|给我(?:一些|一点)?鼓励",
    re.IGNORECASE,
)
_FOOD_RE = re.compile(
    r"(?:吃什么|吃啥|吃点啥|推荐.{0,8}(?:吃|餐|饭)|午饭|晚饭|早餐|夜宵|饿了)", re.IGNORECASE
)
_LEISURE_RE = re.compile(
    r"周末.{0,8}(?:干嘛|做什么|去哪|怎么过|安排)|推荐.{0,8}(?:电影|书|音乐|游戏)|"
    r"无聊|放松一下|出去玩|去哪儿玩|哪里好玩",
    re.IGNORECASE,
)
_CHAT_RE = re.compile(
    r"^(?:陪我)?聊(?:聊|一会|一会儿|会儿)(?:天|儿)?(?:吧|呀|啊|哦)?$|^和我聊聊(?:天|吧)?$|^我们聊聊(?:天|吧)?$|^想和你聊聊(?:天|吧)?$|"
    r"^再说点(?:什么|别的)$",
    re.IGNORECASE,
)
_NAME_RE = re.compile(
    r"^(?:你好[，,\s]*)?(?:我叫|我的名字是|请叫我|叫我)"
    r"([\u4e00-\u9fffA-Za-z][\u4e00-\u9fffA-Za-z0-9_·]{0,11}?)"
    r"(?=$|[，,。.!！?？\s]|很高兴|呀|啊|哦|呢)",
    re.IGNORECASE,
)
_EN_NAME_RE = re.compile(
    r"^(?:hi[,\s]+|hello[,\s]+)?(?:my name is|i am called|call me)\s+"
    r"([A-Za-z][A-Za-z0-9 _-]{0,23}?)(?=$|[,.!?\s])",
    re.IGNORECASE,
)

_INTERNAL_HINTS = re.compile(
    r"公司|企业|内部|员工|同事|老板|经理|主管|领导|ceo|董事长|总经理|部门|人事|人力|hr|"
    r"财务|法务|行政|研发|产品部|项目部|制度|规定|政策|流程|手续|申请|审批|报销|差旅|"
    r"出差|住宿|餐补|考勤|迟到|早退|请假|休假|年假|病假|事假|婚假|产假|加班|调休|入职|"
    r"转正|试用期|离职|合同|采购|供应商|验收|付款|发票|工资|薪资|薪酬|绩效|社保|公积金|"
    r"福利|招聘|内推|访客|密码|账号|机密|信息安全|工牌|培训|办公用品|全员会|复盘|里程碑|"
    r"延期|pmo|工位|电脑|vpn|知识库|资料|文档|手册|"
    r"\b(?:company|employee|manager|policy|reimbursement|payroll|onboarding|procurement|password|visitor)\b",
    re.IGNORECASE,
)

_SERVICE_VOICE_RE = re.compile(
    r"有什么(?:可以|能)?帮(?:助|到)?(?:你|您)|有什么(?:可以|能)?为(?:你|您)(?:做|效劳)|"
    r"很高兴(?:见到|认识|为|帮)(?:你|您)|"
    r"随时(?:为|帮|给)(?:你|您)(?:服务|效劳|帮助)|"
    r"(?:作为|我是)?(?:一个|一名)?(?:ai|人工智能)(?:助手|模型|语言模型)?|"
    r"希望(?:这些|这个|以上)?(?:信息|回答|内容)?对(?:你|您)有(?:所)?帮助|"
    r"(?:如果|若)(?:你|您)还有(?:其他|任何|别的)(?:问题|需要)|"
    r"我能帮(?:你|您)(?:做)?(?:什么|啥)|请问我(?:能|可以)帮你什么",
    re.IGNORECASE,
)
_EMPTY_JOKE_PROMISE_RE = re.compile(
    r"^(?:好的|好|行|当然|没问题)?我(?:来|给|来给|给你|给您)(?:你|您)?讲(?:个|一个|一则)笑话[。.!！]?$"
)
_JOKE_LEAD_IN_RE = re.compile(
    r"^(?:知源\s*[:：]\s*)?"
    r"(?:好的|好|行|当然|没问题)?[，,。.!！\s]*"
    r"(?:我)?(?:来|给|来给|给你|给您)?(?:你|您)?讲(?:个|一个|一则)笑话"
    r"[。.!！:：\s]+",
    re.IGNORECASE,
)
_SERVICE_VOICE_EN_RE = re.compile(
    r"how can i (?:help|assist) you|what can i (?:do )?for you|happy to (?:help|assist)|"
    r"as an ai(?: language model)?|hope (?:this|that) helps|feel free to ask",
    re.IGNORECASE,
)


def _compact(text: str) -> str:
    return _PUNCT_RE.sub("", fold(text))


def detect_chat_intent(question: str) -> dict[str, Any] | None:
    """Return a small-talk intent when the whole message is conversational."""

    raw = fold(question).strip()
    spaced = re.sub(r"\s+", " ", re.sub(r"[!！。.~～，,、?？…]+", " ", raw)).strip()
    compact = re.sub(r"\s+", "", spaced)
    if not compact or len(compact) > 80:
        return None
    # English multi-word phrases need their spaces, so handle them before the
    # compact Chinese checks.  Single-word forms are covered by both paths.
    if spaced in {"hello", "hi", "hey", "good morning", "good afternoon", "good evening", "morning", "evening"}:
        return {"intent": "greeting", "label": CHAT_INTENT_LABELS["greeting"]}
    if spaced in {"thanks", "thank you", "thanks a lot", "thank you very much", "thx", "appreciate it"}:
        return {"intent": "thanks", "label": CHAT_INTENT_LABELS["thanks"]}
    if spaced in {"bye", "goodbye", "see you", "see ya", "good night"}:
        return {"intent": "goodbye", "label": CHAT_INTENT_LABELS["goodbye"]}
    if spaced in {"how are you", "how is it going", "how's it going", "what's up", "whats up"}:
        return {"intent": "wellbeing", "label": CHAT_INTENT_LABELS["wellbeing"]}
    if spaced in {"who are you", "what can you do", "help"}:
        return {"intent": "identity", "label": CHAT_INTENT_LABELS["identity"]}
    if "joke" in spaced and len(spaced) <= 40:
        return {"intent": "joke", "label": CHAT_INTENT_LABELS["joke"]}
    if spaced in {"i'm sad", "i am sad", "i'm tired", "i am tired", "i'm stressed", "i am stressed", "i'm exhausted", "i am exhausted"}:
        return {"intent": "mood", "label": CHAT_INTENT_LABELS["mood"]}
    # Check exact categories before greeting stripping so “你好吗” is not
    # mistaken for a plain “你好”.
    if _GOODBYE_RE.fullmatch(compact):
        return {"intent": "goodbye", "label": CHAT_INTENT_LABELS["goodbye"]}
    if _THANKS_RE.fullmatch(compact):
        return {"intent": "thanks", "label": CHAT_INTENT_LABELS["thanks"]}
    if _WELLBEING_RE.fullmatch(compact):
        return {"intent": "wellbeing", "label": CHAT_INTENT_LABELS["wellbeing"]}
    if _IDENTITY_RE.fullmatch(compact):
        return {"intent": "identity", "label": CHAT_INTENT_LABELS["identity"]}
    if _GREETING_RE.fullmatch(compact):
        return {"intent": "greeting", "label": CHAT_INTENT_LABELS["greeting"]}
    if _ENCOURAGE_RE.fullmatch(compact):
        return {"intent": "encourage", "label": CHAT_INTENT_LABELS["encourage"]}
    name_match = _NAME_RE.match(raw) or _EN_NAME_RE.match(raw)
    if name_match and len(raw) <= 48:
        return {
            "intent": "name_intro",
            "label": CHAT_INTENT_LABELS["name_intro"],
            "name": name_match.group(1).strip(),
        }
    internal = looks_like_internal_question(question)
    if _CHAT_RE.fullmatch(compact):
        if internal:
            return None
        return {"intent": "chat", "label": CHAT_INTENT_LABELS["chat"]}
    if _JOKE_RE.search(compact) and len(compact) <= 32:
        if internal:
            return None
        return {"intent": "joke", "label": CHAT_INTENT_LABELS["joke"]}
    if len(compact) <= 60 and _MOOD_RE.search(spaced):
        return {"intent": "mood", "label": CHAT_INTENT_LABELS["mood"]}
    if len(compact) <= 32 and _FOOD_RE.search(compact):
        if internal:
            return None
        return {"intent": "food", "label": CHAT_INTENT_LABELS["food"]}
    if len(compact) <= 36 and _LEISURE_RE.search(compact):
        if internal:
            return None
        return {"intent": "leisure", "label": CHAT_INTENT_LABELS["leisure"]}
    return None


def looks_like_internal_question(question: str) -> bool:
    """Bias ambiguous questions toward grounded enterprise answers/refusals."""

    folded = fold(question)
    if _PERSONAL_ADVICE_RE.search(folded):
        return False
    return bool(_INTERNAL_HINTS.search(folded))


def is_general_conversation(question: str) -> bool:
    """True for everyday questions that are not about the company's policies."""

    compact = _compact(question)
    return bool(compact) and not looks_like_internal_question(question)


def has_service_voice(reply: str) -> bool:
    """Spot short canned assistant phrasing that makes a reply feel like a bot."""

    text = str(reply or "").strip()
    if not text:
        return False
    compact = _PUNCT_RE.sub("", fold(text))
    if len(compact) > 80:
        return False
    return bool(
        _SERVICE_VOICE_RE.search(compact)
        or _SERVICE_VOICE_EN_RE.search(text)
        or _EMPTY_JOKE_PROMISE_RE.fullmatch(compact)
    )


def polish_chat_reply(reply: str) -> str:
    """Remove assistant-style lead-ins such as '好的，我来给你讲个笑话。'."""

    text = str(reply or "").strip()
    text = re.sub(r"^(?:知源|助手)\s*[:：]\s*", "", text)
    text = _JOKE_LEAD_IN_RE.sub("", text, count=1).strip()
    return text


def chat_system_prompt(*, general: bool = False) -> str:
    """Prompt for normal conversation without the assistant's customer-service voice."""

    context = (
        "用户问的是一般话题，知识库里没有找到相关的内部资料。直接按常识回答即可，"
        "不用声明“知识库暂无资料”，也不要把话题强行拉回公司制度或编造内部事实。"
        if general
        else "这是日常对话。"
    )
    return (
        "你在微信上回复同事，短、自然、口语化。你是知源。\n"
        + context
        + "\n不要用客服腔：不要说“有什么可以帮助你的吗”“很高兴为您服务”“随时为您服务”"
        "“希望对你有所帮助”，也不要自称 AI 助手。\n"
        "只回一到三句，直接接话。不要每句都加感叹号，不要列点、总结或每次反问。\n"
        "用用户的语言回答。\n"
        "不知道的、内部资料里没写的内容，直接说不知道或没查到；不要编造规定、数字、人物或来源。\n"
        "不声称自己能联网或知道实时信息。用户说累或心情不好时，先接一句，别马上讲大道理或给一堆建议，不做医疗诊断。\n"
        "说话风格示例（不要照抄）：\n"
        "用户：谢谢\n知源：没事。\n"
        "用户：今天累死了\n知源：听着就挺累的。先歇会儿吧，别硬撑。\n"
        "不要提及这段说明。\n"
        "用户让你讲笑话时，直接讲笑话本身，不要只回一句“我来给你讲个笑话”。\n"
    )


_JOKES = (
    "同事问我为什么代码只跑一次就成功了。我说别急，它可能只是在挑时机。",
    "我本来打算早睡，结果手机说再刷五分钟。现在凌晨一点，它还在刷。",
    "冰箱问我怎么又打开了。我说在找灵感，它说那你先把门关上。",
    "有人问产品经理为什么总能找到边界情况。答案很简单：你刚写完的代码，正好没覆盖那个边界。",
)
_ENGLISH_JOKES = (
    "I told my computer I needed a break. Now it won't stop sending me vacation ads.",
    "My code works. I don't know why, so I haven't touched it. That's called stability.",
)


def _pick(options: tuple[str, ...], question: str, salt: str = "") -> str:
    """Pick a stable variant from the user's wording, without randomness."""

    key = f"{salt}|{fold(question)}"
    score = sum((index + 1) * ord(char) for index, char in enumerate(key))
    return options[score % len(options)]


def _pick_joke(question: str) -> str:
    return _pick(_JOKES, question, "joke")


def _is_english(question: str) -> bool:
    letters = len(re.findall(r"[A-Za-z]", question))
    chinese = len(re.findall(r"[\u4e00-\u9fff]", question))
    return letters > chinese


def _offline_english_reply(kind: str, intent: dict[str, Any], question: str) -> str:
    if kind == "greeting":
        lower = question.lower()
        if "morning" in lower:
            return _pick(("Morning. How's it going?", "Morning. Sleep okay?"), question, kind)
        if "evening" in lower:
            return _pick(("Evening. Long day?", "Evening. How was your day?"), question, kind)
        return _pick(("Hey. What's up?", "Hi. You alright?", "Hey, there."), question, kind)
    if kind == "thanks":
        return _pick(("No worries.", "Anytime."), question, kind)
    if kind == "goodbye":
        if "good night" in question.lower():
            return "Night. Sleep well."
        return _pick(("See you.", "Take care."), question, kind)
    if kind == "wellbeing":
        return _pick(("Not bad. You?", "Pretty good. How about you?"), question, kind)
    if kind == "identity":
        return "I'm Zhiyuan. I look things up in the local knowledge base, and I can just chat too."
    if kind == "name_intro":
        return f"Nice to meet you, {intent.get('name') or 'you'}. I'm Zhiyuan."
    if kind == "joke":
        return _pick(_ENGLISH_JOKES, question, kind)
    if kind == "mood":
        if any(word in question.lower() for word in ("tired", "exhausted")):
            return _pick(
                (
                    "That sounds exhausting. Take a break if you can.",
                    "You sound worn out. Don't push through it—sit down for a bit.",
                ),
                question,
                kind,
            )
        return _pick(("That sounds rough. Want to talk about it?", "That's a lot to carry. I'm here."), question, kind)
    if kind == "encourage":
        return _pick(
            (
                "You've come further than you think. One small step at a time.",
                "You're still showing up. That counts. Pick one small thing and start there.",
            ),
            question,
            kind,
        )
    if kind == "food":
        return _pick(
            (
                "Something hot and simple—noodles, or a rice bowl with greens.",
                "Don't overthink lunch. A warm, proper meal beats snacks.",
            ),
            question,
            kind,
        )
    if kind == "leisure":
        return _pick(
            (
                "A short walk or a light movie. Keep it small.",
                "Try a café you've never been to, or stay in with something easy to watch.",
            ),
            question,
            kind,
        )
    if kind == "chat":
        return _pick(("Sure. What's on your mind?", "I'm here. Say what you want."), question, kind)
    if "weather" in question.lower():
        return "I can't see live weather offline. Check your phone's weather app?"
    return "I can't answer that offline—I only have a few small-talk lines and no model connected."


def offline_chat_reply(intent: dict[str, Any], question: str) -> str:
    """Short, plain conversation lines for the no-model mode.

    These are still deterministic templates, but they avoid the old
    customer-service rhythm: no exclamation marks, no forced follow-up
    question, no product pitch and no long lecture after “我有点累”.
    """

    kind = str(intent.get("intent") or "general")
    if _is_english(question):
        return _offline_english_reply(kind, intent, question)
    if kind == "greeting":
        if "在吗" in question or "在么" in question or "在嘛" in question:
            return "在。怎么了？"
        if "早上" in question or "早安" in question:
            return _pick(("早。昨晚睡得怎么样？", "早上好。今天忙不忙？"), question, kind)
        if "上午" in question:
            return _pick(("上午好。今天顺利吗？", "上午好。手头事情多吗？"), question, kind)
        if "中午" in question:
            return _pick(("中午好。吃过饭没？", "中午好。今天中午吃什么？"), question, kind)
        if "下午" in question:
            return _pick(("下午好。今天还顺利吗？", "下午好。起来走两步，别一直坐着。"), question, kind)
        if "晚上" in question:
            return _pick(("晚上好。今天忙完了吗？", "晚上好。今天过得怎么样？"), question, kind)
        return _pick(("在呢。怎么了？", "嗯，我在。你说。", "来了。今天怎么样？"), question, kind)
    if kind == "name_intro":
        name = intent.get("name") or "你"
        return _pick(
            (
                f"{name}，认识一下，我叫知源。以后查资料或者想随便聊聊，都可以找我。",
                f"记住了，{name}。我是知源，有事说一声。",
            ),
            question,
            kind,
        )
    if kind == "thanks":
        return _pick(("没事。", "不客气。", "能帮上就好。"), question, kind)
    if kind == "goodbye":
        if "晚安" in question:
            return _pick(("晚安，早点休息。", "晚安。"), question, kind)
        return _pick(("行，回见。", "好，拜拜。", "嗯，下次聊。"), question, kind)
    if kind == "wellbeing":
        if "吃" in question:
            return _pick(("还没呢，你呢？", "刚吃过。你呢？"), question, kind)
        if "干嘛" in question:
            return _pick(("没干嘛，歇着呢。你呢？", "刚忙完一点事。你呢？"), question, kind)
        if "忙吗" in question or "还能聊" in question:
            return _pick(("还好，这会儿有空。你说。", "不算太忙。怎么了？"), question, kind)
        return _pick(("还行。你呢？", "挺好的。你今天怎么样？", "老样子。你那边呢？"), question, kind)
    if kind == "identity":
        return _pick(
            (
                "我叫知源，平时帮你查公司资料，也能陪你聊两句。",
                "知源。可以查资料、看看文档，也能随便聊聊。",
            ),
            question,
            kind,
        )
    if kind == "joke":
        return _pick_joke(question)
    if kind == "mood":
        if re.search(r"累|疲惫|加班|没睡", question):
            options = (
                "听着就挺累的。先把手头的事放一放，缓口气再说。",
                "那就别硬撑了，歇一会儿。想说的话，我听着。",
            )
        elif re.search(r"压力|焦虑|紧张|担心|烦躁|烦死|很烦|好烦", question):
            options = (
                "压得有点紧吧。先别想一口气解决，挑最急的一件就行。",
                "听着挺绷的。起来走两步，回来再说。",
            )
        elif re.search(r"失眠|睡不着", question):
            options = (
                "睡不着挺磨人的。别逼自己睡，先把脑子里那件事倒出来。",
                "夜里容易越想越清醒。想聊聊吗？",
            )
        elif re.search(r"难过|伤心|想哭|失恋|委屈|失败|沮丧|不开心|心情不好|心情很差", question):
            options = (
                "心里不好受吧。想说就说，我在这儿听着。",
                "嗯，确实挺难受的。不用急着装没事。",
            )
        elif re.search(r"emo", question, re.IGNORECASE):
            options = (
                "今天情绪有点低吧。不用急着好起来，先缓一会儿。",
                "嗯，emo 的时候不太想说话也正常。我在。",
            )
        else:
            options = (
                "听你这么说，今天不太轻松。我在，想聊就聊。",
                "先抱抱。慢慢说，不着急。",
            )
        return _pick(options, question, kind)
    if kind == "encourage":
        return _pick(
            (
                "能一直把手上的事往前推，就挺厉害的。别把自己说小了。",
                "能撑到现在不简单。眼前这一步先迈出去，剩下的慢慢来。",
            ),
            question,
            kind,
        )
    if kind == "food":
        if "早" in question:
            return _pick(
                (
                    "早饭别凑合，热乎的来一份，鸡蛋牛奶或者豆浆包子都行。",
                    "早上吃口热的，别空着肚子出门。",
                ),
                question,
                kind,
            )
        if "夜宵" in question:
            return _pick(("夜宵别吃太重，热牛奶或者一小碗面就行。", "太晚了别吃太油，垫一口就行。"), question, kind)
        if "晚" in question:
            return _pick(
                (
                    "晚上吃点清淡的，面或者粥配个菜。太油腻了夜里不舒服。",
                    "晚饭别拖太晚，一荤一素就够了。",
                ),
                question,
                kind,
            )
        if "午" in question:
            return _pick(
                (
                    "中午来碗热汤面，或者一荤一素配米饭。别又拿零食顶过去。",
                    "想省事就常吃的盖饭，加份青菜。",
                ),
                question,
                kind,
            )
        return _pick(
            (
                "想吃舒服点就热汤面，想省事就常吃的盖饭，加份青菜。",
                "先吃点热乎的，别拿零食凑合。",
            ),
            question,
            kind,
        )
    if kind == "leisure":
        return _pick(
            (
                "不想跑远就找家咖啡馆坐坐，或者去公园走一圈。想宅就挑部短点的电影。",
                "无聊就出门走二十分钟，回来洗个澡；不想动就找部喜剧，别刷短视频刷一下午。",
            ),
            question,
            kind,
        )
    if kind == "chat":
        return _pick(("嗯，我在。想说什么都行。", "你说，我听着。", "行啊。今天有什么想聊的？"), question, kind)
    if "天气" in question or re.search(r"\bweather\b", question, re.IGNORECASE):
        return _pick(("离线看不到实时天气。你查下手机天气？", "我这儿没联网，天气得看手机的。"), question, kind)
    return _pick(
        (
            "这个我离线答不了，只带了点日常闲聊，没接模型。要不换个话题，或者把问题说具体点？",
            "这个超出我离线能聊的范围了，没接模型，答不了准话。可以换个我帮得上的话题。",
        ),
        question,
        kind,
    )
