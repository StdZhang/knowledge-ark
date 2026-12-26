"""Question collection, triage tickets and the manager -> boss escalation loop.

The assistant does not have to answer everything perfectly.  Unanswered
internal questions are classified, deduplicated for frequency counting and
forwarded to a manager.  A manager can answer or escalate to the boss; answered
tickets can be turned into an FAQ document so future questions are grounded.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path
from typing import Any

from .models import utc_now_iso
from .text import fold, strip_question_filler

CATEGORIES: tuple[tuple[str, str, str], ...] = (
    (
        "leave",
        "休假与考勤",
        r"年假|病假|事假|婚假|产假|陪产假|育儿假|丧假|请假|休假|假期|考勤|迟到|早退|加班|调休|打卡|旷工|外出",
    ),
    (
        "travel",
        "差旅与报销",
        r"差旅|出差|住宿|酒店|餐补|餐费|交通|机票|火车|高铁|报销|发票|航班|改签|住宿费|出差补贴|出差申请",
    ),
    (
        "security",
        "信息安全",
        r"密码|口令|机密|保密|访客|外来人员|信息安全|数据外发|泄露|外泄|权限|账号|vpn|门禁|工牌",
    ),
    (
        "onboarding",
        "入职与培训",
        r"入职|新员工|新人|报到|试用期|转正|培训|外部学习|外部培训|导师|带教",
    ),
    (
        "compensation",
        "薪酬与福利",
        r"工资|薪资|薪酬|绩效|年终奖|奖金|社保|公积金|福利|体检|商业保险|个税|补贴",
    ),
    (
        "project",
        "项目交付",
        r"项目|复盘|里程碑|延期|交付|pmo|需求评审|项目验收",
    ),
    (
        "procurement",
        "采购与合同",
        r"采购|供应商|合同|比价|三家|招标|询价|付款|请款|验收|用印|盖章",
    ),
    (
        "office",
        "行政与办公",
        r"办公用品|工位|电脑|全员会|会议室|办公设备|行政|办公桌|饮水|食堂|班车|停车|宠物",
    ),
)
_OTHER_CATEGORY = {"key": "other", "label": "其他"}

STATUS_LABELS = {
    "pending_manager": "已转给经理",
    "pending_boss": "已升级给老板",
    "answered": "已回复",
}


class QuestionNotFoundError(LookupError):
    """The ticket does not exist."""


class QuestionPermissionError(PermissionError):
    """The current role may not perform this question workflow action."""


class QuestionStateError(RuntimeError):
    """The ticket is not in a state that allows the requested action."""


def classify_question(question: str) -> dict[str, str]:
    """Assign one reviewable category; useful for grouping the manager board."""

    text = fold(question)
    for key, label, pattern in CATEGORIES:
        if re.search(pattern, text, re.IGNORECASE):
            return {"key": key, "label": label}
    return dict(_OTHER_CATEGORY)


def normalize_question_key(question: str) -> str:
    """A stable key for grouping near-identical employee questions."""

    try:
        focus = strip_question_filler(question)
    except Exception:
        focus = fold(question)
    compact = re.sub(r"[^\w\u4e00-\u9fff]+", "", fold(focus))
    if not compact:
        compact = re.sub(r"[^\w\u4e00-\u9fff]+", "", fold(question))
    return compact[:160] or "empty"


def _ticket_public(row: sqlite3.Row, *, ask_count: int = 0, asker_count: int = 0) -> dict[str, Any]:
    status = str(row["status"])
    return {
        "id": row["id"],
        "question": row["question"],
        "normalized": row["normalized"],
        "category_key": row["category_key"],
        "category_label": row["category_label"],
        "asker_id": row["asker_id"],
        "asker_name": row["asker_name"],
        "status": status,
        "status_label": STATUS_LABELS.get(status, status),
        "answer": row["answer"] or "",
        "answered_by_id": row["answered_by_id"],
        "answered_by_name": row["answered_by_name"],
        "answered_by_role": row["answered_by_role"],
        "answered_at": row["answered_at"],
        "escalated_at": row["escalated_at"],
        "escalated_by_name": row["escalated_by_name"],
        "published_source": row["published_source"],
        "published_title": row["published_title"],
        "published_at": row["published_at"],
        "ask_count": int(ask_count),
        "asker_count": int(asker_count),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


class QuestionStore:
    """Local SQLite store for employee questions, tickets and FAQ publications."""

    def __init__(self, db_path: str | Path, *, hot_count: int = 3, hot_askers: int = 2) -> None:
        self.db_path = Path(db_path)
        self.hot_count = max(1, int(hot_count))
        self.hot_askers = max(1, int(hot_askers))
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(str(self.db_path), timeout=10.0)
        connection.row_factory = sqlite3.Row
        return connection

    def _init_schema(self) -> None:
        with closing(self._connect()) as connection:
            with connection:
                connection.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS question_events (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        question TEXT NOT NULL,
                        normalized TEXT NOT NULL,
                        category_key TEXT NOT NULL,
                        category_label TEXT NOT NULL,
                        asker_id TEXT NOT NULL,
                        asker_name TEXT NOT NULL,
                        outcome TEXT NOT NULL,
                        ticket_id TEXT,
                        created_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_question_events_norm
                        ON question_events(normalized);
                    CREATE INDEX IF NOT EXISTS idx_question_events_asker
                        ON question_events(asker_id, id DESC);
                    CREATE INDEX IF NOT EXISTS idx_question_events_ticket
                        ON question_events(ticket_id);
                    CREATE TABLE IF NOT EXISTS question_tickets (
                        id TEXT PRIMARY KEY,
                        question TEXT NOT NULL,
                        normalized TEXT NOT NULL,
                        category_key TEXT NOT NULL,
                        category_label TEXT NOT NULL,
                        asker_id TEXT NOT NULL,
                        asker_name TEXT NOT NULL,
                        status TEXT NOT NULL DEFAULT 'pending_manager'
                            CHECK(status IN ('pending_manager', 'pending_boss', 'answered')),
                        answer TEXT NOT NULL DEFAULT '',
                        answered_by_id TEXT,
                        answered_by_name TEXT,
                        answered_by_role TEXT,
                        answered_at TEXT,
                        escalated_at TEXT,
                        escalated_by_name TEXT,
                        published_source TEXT,
                        published_title TEXT,
                        published_at TEXT,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_question_tickets_norm
                        ON question_tickets(normalized, status);
                    CREATE INDEX IF NOT EXISTS idx_question_tickets_status
                        ON question_tickets(status, updated_at DESC);
                    CREATE TABLE IF NOT EXISTS faq_publications (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        ticket_id TEXT NOT NULL,
                        question TEXT NOT NULL,
                        normalized TEXT NOT NULL,
                        category_key TEXT NOT NULL,
                        category_label TEXT NOT NULL,
                        title TEXT NOT NULL,
                        source TEXT NOT NULL,
                        published_by_id TEXT,
                        published_by_name TEXT,
                        created_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_faq_publications_norm
                        ON faq_publications(normalized);
                    """
                )

    @staticmethod
    def _id() -> str:
        return "q_" + uuid.uuid4().hex[:12]

    def _ticket_stats(self, connection: sqlite3.Connection, ticket_id: str) -> dict[str, int]:
        row = connection.execute(
            "SELECT COUNT(*) AS ask_count, COUNT(DISTINCT asker_id) AS asker_count "
            "FROM question_events WHERE ticket_id = ?",
            (ticket_id,),
        ).fetchone()
        return {
            "ask_count": int(row["ask_count"] or 0),
            "asker_count": int(row["asker_count"] or 0),
        }

    def _public_ticket(self, connection: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
        return _ticket_public(row, **self._ticket_stats(connection, str(row["id"])))

    def record_question(
        self,
        question: str,
        asker: dict[str, Any],
        *,
        needs_ticket: bool,
        outcome: str = "self_served",
    ) -> dict[str, Any]:
        """Log one question and open/link a ticket when the assistant could not answer."""

        clean = str(question or "").strip()
        if not clean:
            raise ValueError("问题不能为空")
        if len(clean) > 4000:
            clean = clean[:4000]
        normalized = normalize_question_key(clean)
        category = classify_question(clean)
        now = utc_now_iso()
        ticket: dict[str, Any] | None = None
        with closing(self._connect()) as connection:
            with connection:
                ticket_row: sqlite3.Row | None = None
                if needs_ticket:
                    ticket_row = connection.execute(
                        "SELECT * FROM question_tickets "
                        "WHERE normalized = ? AND status IN ('pending_manager', 'pending_boss') "
                        "ORDER BY updated_at DESC, rowid DESC LIMIT 1",
                        (normalized,),
                    ).fetchone()
                    if ticket_row is not None:
                        outcome = "ticket_linked"
                    else:
                        ticket_id = self._id()
                        connection.execute(
                            "INSERT INTO question_tickets("
                            "id, question, normalized, category_key, category_label, asker_id, asker_name, "
                            "status, answer, created_at, updated_at"
                            ") VALUES (?, ?, ?, ?, ?, ?, ?, 'pending_manager', '', ?, ?)",
                            (
                                ticket_id,
                                clean,
                                normalized,
                                category["key"],
                                category["label"],
                                str(asker.get("id") or "local"),
                                str(asker.get("display_name") or asker.get("username") or "本地用户"),
                                now,
                                now,
                            ),
                        )
                        outcome = "ticket_created"
                        ticket_row = connection.execute(
                            "SELECT * FROM question_tickets WHERE id = ?", (ticket_id,)
                        ).fetchone()
                cursor = connection.execute(
                    "INSERT INTO question_events("
                    "question, normalized, category_key, category_label, asker_id, asker_name, "
                    "outcome, ticket_id, created_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        clean,
                        normalized,
                        category["key"],
                        category["label"],
                        str(asker.get("id") or "local"),
                        str(asker.get("display_name") or asker.get("username") or "本地用户"),
                        outcome,
                        ticket_row["id"] if ticket_row is not None else None,
                        now,
                    ),
                )
                if ticket_row is not None:
                    ticket = self._public_ticket(connection, ticket_row)
                return {
                    "event_id": int(cursor.lastrowid),
                    "outcome": outcome,
                    "category": category,
                    "ticket": ticket,
                }

    def get_ticket(self, ticket_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT * FROM question_tickets WHERE id = ?", (ticket_id,)
            ).fetchone()
            return self._public_ticket(connection, row) if row is not None else None

    def mine(self, asker_id: str) -> dict[str, Any]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT DISTINCT t.* FROM question_tickets t "
                "JOIN question_events e ON e.ticket_id = t.id "
                "WHERE e.asker_id = ? "
                "ORDER BY t.updated_at DESC, t.created_at DESC LIMIT 100",
                (str(asker_id),),
            ).fetchall()
            tickets = [self._public_ticket(connection, row) for row in rows]
            pending = sum(1 for item in tickets if item["status"] in {"pending_manager", "pending_boss"})
            return {
                "tickets": tickets,
                "summary": {"pending": pending, "answered": len(tickets) - pending, "total": len(tickets)},
            }

    def counts_for_normalized(self, normalized: str) -> dict[str, int]:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS ask_count, COUNT(DISTINCT asker_id) AS asker_count "
                "FROM question_events WHERE normalized = ?",
                (normalized,),
            ).fetchone()
            return {
                "ask_count": int(row["ask_count"] or 0),
                "asker_count": int(row["asker_count"] or 0),
            }

    def answer_ticket(self, ticket_id: str, answer: str, actor: dict[str, Any]) -> dict[str, Any]:
        text = str(answer or "").strip()
        if not text:
            raise ValueError("答复不能为空")
        if len(text) > 4000:
            raise ValueError("答复最多 4000 个字符")
        role = str(actor.get("role") or "")
        now = utc_now_iso()
        with closing(self._connect()) as connection:
            with connection:
                row = connection.execute(
                    "SELECT * FROM question_tickets WHERE id = ?", (ticket_id,)
                ).fetchone()
                if row is None:
                    raise QuestionNotFoundError("问题不存在")
                status = str(row["status"])
                if status == "answered":
                    raise QuestionStateError("这个问题已经回复过了")
                if status == "pending_boss" and role != "admin":
                    raise QuestionPermissionError("这个问题已经转给老板，由老板回复")
                if status == "pending_manager" and role not in {"manager", "admin"}:
                    raise QuestionPermissionError("只有经理或老板可以回复员工问题")
                connection.execute(
                    "UPDATE question_tickets SET status = 'answered', answer = ?, "
                    "answered_by_id = ?, answered_by_name = ?, answered_by_role = ?, "
                    "answered_at = ?, updated_at = ? WHERE id = ?",
                    (
                        text,
                        str(actor.get("id") or ""),
                        str(actor.get("display_name") or actor.get("username") or role),
                        role,
                        now,
                        now,
                        ticket_id,
                    ),
                )
                updated = connection.execute(
                    "SELECT * FROM question_tickets WHERE id = ?", (ticket_id,)
                ).fetchone()
                return self._public_ticket(connection, updated)

    def escalate_ticket(self, ticket_id: str, actor: dict[str, Any]) -> dict[str, Any]:
        if str(actor.get("role") or "") != "manager":
            raise QuestionPermissionError("只有经理可以把问题转给老板")
        now = utc_now_iso()
        with closing(self._connect()) as connection:
            with connection:
                row = connection.execute(
                    "SELECT * FROM question_tickets WHERE id = ?", (ticket_id,)
                ).fetchone()
                if row is None:
                    raise QuestionNotFoundError("问题不存在")
                status = str(row["status"])
                if status == "pending_boss":
                    raise QuestionStateError("这个问题已经转给老板了")
                if status != "pending_manager":
                    raise QuestionStateError("只有待经理处理的问题可以转给老板")
                connection.execute(
                    "UPDATE question_tickets SET status = 'pending_boss', "
                    "escalated_at = ?, escalated_by_name = ?, updated_at = ? WHERE id = ?",
                    (
                        now,
                        str(actor.get("display_name") or actor.get("username") or "经理"),
                        now,
                        ticket_id,
                    ),
                )
                updated = connection.execute(
                    "SELECT * FROM question_tickets WHERE id = ?", (ticket_id,)
                ).fetchone()
                return self._public_ticket(connection, updated)

    def mark_published(
        self,
        ticket_id: str,
        *,
        source: str,
        title: str,
        actor: dict[str, Any],
    ) -> dict[str, Any]:
        if str(actor.get("role") or "") not in {"manager", "admin"}:
            raise QuestionPermissionError("只有经理或老板可以补充资料")
        now = utc_now_iso()
        with closing(self._connect()) as connection:
            with connection:
                row = connection.execute(
                    "SELECT * FROM question_tickets WHERE id = ?", (ticket_id,)
                ).fetchone()
                if row is None:
                    raise QuestionNotFoundError("问题不存在")
                if str(row["status"]) != "answered":
                    raise QuestionStateError("先回复员工，再补充到资料库")
                if row["published_source"]:
                    raise QuestionStateError("这个问题已经补充到资料库了")
                connection.execute(
                    "UPDATE question_tickets SET published_source = ?, published_title = ?, "
                    "published_at = ?, updated_at = ? WHERE id = ?",
                    (source, title, now, now, ticket_id),
                )
                connection.execute(
                    "INSERT INTO faq_publications("
                    "ticket_id, question, normalized, category_key, category_label, title, source, "
                    "published_by_id, published_by_name, created_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        ticket_id,
                        row["question"],
                        row["normalized"],
                        row["category_key"],
                        row["category_label"],
                        title,
                        source,
                        str(actor.get("id") or ""),
                        str(actor.get("display_name") or actor.get("username") or ""),
                        now,
                    ),
                )
                updated = connection.execute(
                    "SELECT * FROM question_tickets WHERE id = ?", (ticket_id,)
                ).fetchone()
                return self._public_ticket(connection, updated)

    def dashboard(self, actor: dict[str, Any]) -> dict[str, Any]:
        role = str(actor.get("role") or "")
        if role not in {"manager", "admin"}:
            raise QuestionPermissionError("仅老板或经理可以查看问题看板")
        with closing(self._connect()) as connection:
            status_rows = connection.execute(
                "SELECT status, COUNT(*) AS count FROM question_tickets GROUP BY status"
            ).fetchall()
            status_counts = {str(row["status"]): int(row["count"]) for row in status_rows}
            event_row = connection.execute(
                "SELECT COUNT(*) AS events, COUNT(DISTINCT asker_id) AS askers "
                "FROM question_events"
            ).fetchone()

            if role == "admin":
                pending_rows = connection.execute(
                    "SELECT * FROM question_tickets "
                    "WHERE status IN ('pending_manager', 'pending_boss') "
                    "ORDER BY updated_at DESC, rowid DESC LIMIT 100"
                ).fetchall()
            else:
                pending_rows = connection.execute(
                    "SELECT * FROM question_tickets WHERE status = 'pending_manager' "
                    "ORDER BY updated_at DESC, rowid DESC LIMIT 100"
                ).fetchall()
            pending = [self._public_ticket(connection, row) for row in pending_rows]

            answered_rows = connection.execute(
                "SELECT * FROM question_tickets WHERE status = 'answered' "
                "ORDER BY answered_at DESC, updated_at DESC LIMIT 20"
            ).fetchall()
            answered_tickets = [self._public_ticket(connection, row) for row in answered_rows]

            category_rows = connection.execute(
                "SELECT category_key, category_label, COUNT(*) AS events, "
                "COUNT(DISTINCT asker_id) AS askers "
                "FROM question_events GROUP BY category_key, category_label "
                "ORDER BY events DESC, category_label"
            ).fetchall()
            categories = [
                {
                    "key": row["category_key"],
                    "label": row["category_label"],
                    "events": int(row["events"]),
                    "askers": int(row["askers"]),
                }
                for row in category_rows
            ]

            recent_rows = connection.execute(
                "SELECT id, question, category_key, category_label, asker_name, outcome, "
                "ticket_id, created_at FROM question_events ORDER BY id DESC LIMIT 30"
            ).fetchall()
            recent = [dict(row) for row in recent_rows]

            grouped_rows = connection.execute(
                "SELECT normalized, COUNT(*) AS count, COUNT(DISTINCT asker_id) AS askers, "
                "MAX(created_at) AS last_at FROM question_events "
                "GROUP BY normalized ORDER BY count DESC, askers DESC, last_at DESC LIMIT 100"
            ).fetchall()
            hot: list[dict[str, Any]] = []
            for group in grouped_rows:
                count = int(group["count"])
                askers = int(group["askers"])
                if not (count >= self.hot_count and askers >= self.hot_askers):
                    continue
                normalized = str(group["normalized"])
                sample_row = connection.execute(
                    "SELECT * FROM question_events WHERE normalized = ? "
                    "ORDER BY id DESC LIMIT 1",
                    (normalized,),
                ).fetchone()
                answered_row = connection.execute(
                    "SELECT * FROM question_tickets WHERE normalized = ? "
                    "AND status = 'answered' AND answer <> '' "
                    "ORDER BY updated_at DESC, rowid DESC LIMIT 1",
                    (normalized,),
                ).fetchone()
                publication_row = connection.execute(
                    "SELECT * FROM faq_publications WHERE normalized = ? "
                    "ORDER BY id DESC LIMIT 1",
                    (normalized,),
                ).fetchone()
                published = publication_row is not None or bool(
                    answered_row is not None and answered_row["published_source"]
                )
                hot.append(
                    {
                        "normalized": normalized,
                        "question": sample_row["question"] if sample_row is not None else "",
                        "category_key": sample_row["category_key"] if sample_row is not None else "other",
                        "category_label": sample_row["category_label"] if sample_row is not None else "其他",
                        "count": count,
                        "asker_count": askers,
                        "last_asked_at": group["last_at"],
                        "published": published,
                        "published_source": (
                            publication_row["source"] if publication_row is not None else None
                        ),
                        "published_title": (
                            publication_row["title"] if publication_row is not None else None
                        ),
                        "answer_ticket_id": (
                            answered_row["id"]
                            if answered_row is not None and not published
                            else None
                        ),
                        "answer_preview": (
                            str(answered_row["answer"])[:240]
                            if answered_row is not None and not published
                            else ""
                        ),
                        "answered_by_name": (
                            answered_row["answered_by_name"]
                            if answered_row is not None and not published
                            else None
                        ),
                    }
                )

            return {
                "role": role,
                "summary": {
                    "events": int(event_row["events"] or 0),
                    "askers": int(event_row["askers"] or 0),
                    "pending_manager": status_counts.get("pending_manager", 0),
                    "pending_boss": status_counts.get("pending_boss", 0),
                    "answered": status_counts.get("answered", 0),
                    "hot": len(hot),
                },
                "pending_tickets": pending,
                "answered_tickets": answered_tickets,
                "hot_questions": hot,
                "categories": categories,
                "recent_events": recent,
                "thresholds": {"hot_count": self.hot_count, "hot_askers": self.hot_askers},
            }


def build_faq_document(
    ticket: dict[str, Any],
    counts: dict[str, int],
    actor: dict[str, Any],
) -> dict[str, str]:
    """Build a markdown FAQ entry that can be grounded and cited later."""

    question = str(ticket.get("question") or "").strip()
    answer = str(ticket.get("answer") or "").strip()
    if not answer:
        raise ValueError("还没有答复，不能补充资料")
    category_label = str(ticket.get("category_label") or "其他")
    short = re.sub(r"\s+", " ", question).strip()
    if len(short) > 34:
        short = short[:34].rstrip() + "…"
    title = f"常见问题：{short}"
    ask_count = int(counts.get("ask_count") or 0)
    asker_count = int(counts.get("asker_count") or 0)
    published_by = str(actor.get("display_name") or actor.get("username") or "管理员")
    role_label = str(actor.get("role_label") or actor.get("role") or "")
    now = utc_now_iso()
    text = "\n".join(
        [
            f"# {title}",
            "",
            f"分类：{category_label}",
            "",
            "## 员工问题",
            "",
            question,
            "",
            "## 标准答复",
            "",
            answer,
            "",
            "## 补充说明",
            "",
            f"这个问题在员工提问中出现了 {ask_count} 次（{asker_count} 位同事）。"
            f"由 {published_by}（{role_label}）答复并补充进资料库（{now}）。"
            "如后续制度调整，以正式制度文件为准。",
            "",
        ]
    )
    digest = hashlib.sha1(str(ticket.get("normalized") or question).encode("utf-8")).hexdigest()[:10]
    filename = f"faq-{ticket.get('category_key') or 'other'}-{digest}.md"
    return {"title": title, "filename": filename, "text": text}
