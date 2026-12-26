"""A small tool registry for the agent.

Tools are explicit, validated functions.  The calculator uses an AST whitelist
and never calls ``eval`` or executes arbitrary Python code.
"""

from __future__ import annotations

import ast
import json
import math
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .config import Settings
from .knowledge import KnowledgeBase
from .text import fold


class ToolError(RuntimeError):
    """A recoverable tool failure that becomes an observation for the agent."""


@dataclass
class ToolSpec:
    name: str
    title: str
    description: str
    input_schema: dict[str, Any]
    handler: Callable[[dict[str, Any]], Any]
    requires_network: bool = False


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        if spec.name in self._tools:
            raise ValueError(f"工具重复注册：{spec.name}")
        self._tools[spec.name] = spec

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def all(self) -> list[ToolSpec]:
        return list(self._tools.values())

    def names(self) -> list[str]:
        return list(self._tools)

    def descriptions(self) -> list[dict[str, Any]]:
        return [
            {
                "name": spec.name,
                "title": spec.title,
                "description": spec.description,
                "requires_network": spec.requires_network,
            }
            for spec in self._tools.values()
        ]

    def call(self, name: str, arguments: dict[str, Any] | None) -> tuple[bool, str, Any]:
        """Return ``(ok, observation_text, structured_result)``."""

        spec = self.get(name)
        if spec is None:
            return False, f"未知工具：{name}", None
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            return False, "工具参数必须是 JSON 对象", None
        try:
            result = spec.handler(arguments)
            if isinstance(result, str):
                observation = result
            else:
                observation = json.dumps(result, ensure_ascii=False)
            return True, observation, result
        except ToolError as exc:
            return False, f"工具执行失败：{exc}", None
        except Exception as exc:  # keep a bad tool call from crashing the agent
            return False, f"工具执行失败：{type(exc).__name__}: {exc}", None


# ------------------------------------------------------------------ calculator

_BIN_OPS: dict[type[ast.operator], Callable[[Any, Any], Any]] = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b,
    ast.FloorDiv: lambda a, b: a // b,
    ast.Mod: lambda a, b: a % b,
    ast.Pow: lambda a, b: a**b,
}
_UNARY_OPS: dict[type[ast.unaryop], Callable[[Any], Any]] = {
    ast.UAdd: lambda value: +value,
    ast.USub: lambda value: -value,
}
_FUNCTIONS: dict[str, Callable[..., Any]] = {
    "abs": abs,
    "round": round,
    "min": min,
    "max": max,
    "sqrt": math.sqrt,
}
_CONSTANTS = {"pi": math.pi, "e": math.e}


def _ast_depth(node: ast.AST, depth: int = 0) -> int:
    children = list(ast.iter_child_nodes(node))
    if not children:
        return depth
    return max(_ast_depth(child, depth + 1) for child in children)


def safe_calculate(expression: str) -> int | float:
    """Evaluate a small arithmetic expression without arbitrary code execution."""

    if not isinstance(expression, str):
        raise ToolError("表达式必须是字符串")
    raw = fold(expression).strip()
    if not raw:
        raise ToolError("表达式不能为空")
    if len(raw) > 200:
        raise ToolError("表达式过长（最多 200 个字符）")
    raw = raw.replace("×", "*").replace("÷", "/").replace("−", "-").replace("^", "**")
    try:
        tree = ast.parse(raw, mode="eval")
    except SyntaxError as exc:
        raise ToolError("算式语法不正确") from exc
    if sum(1 for _ in ast.walk(tree)) > 80 or _ast_depth(tree) > 20:
        raise ToolError("算式过于复杂")

    def evaluate(node: ast.AST) -> Any:
        if isinstance(node, ast.Expression):
            return evaluate(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
                raise ToolError("只允许数字常量")
            return node.value
        if isinstance(node, ast.Name):
            if node.id in _CONSTANTS:
                return _CONSTANTS[node.id]
            raise ToolError(f"不允许的标识符：{node.id}")
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
            return _UNARY_OPS[type(node.op)](evaluate(node.operand))
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
            left = evaluate(node.left)
            right = evaluate(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 100:
                raise ToolError("指数过大（绝对值不能超过 100）")
            try:
                result = _BIN_OPS[type(node.op)](left, right)
            except ZeroDivisionError as exc:
                raise ToolError("除数不能为 0") from exc
            except (OverflowError, ValueError) as exc:
                raise ToolError(f"数值计算失败：{exc}") from exc
            if isinstance(result, complex):
                raise ToolError("结果不是实数")
            return result
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in _FUNCTIONS:
                raise ToolError("只允许 sqrt、abs、round、min、max 函数")
            if node.keywords or len(node.args) > 8:
                raise ToolError("函数参数过多或使用了不支持的关键字参数")
            arguments = [evaluate(argument) for argument in node.args]
            try:
                return _FUNCTIONS[node.func.id](*arguments)
            except (TypeError, ValueError, ZeroDivisionError) as exc:
                raise ToolError(f"函数计算失败：{exc}") from exc
        raise ToolError("算式包含不支持的语法")

    try:
        result = evaluate(tree)
    except ToolError:
        raise
    except (OverflowError, ValueError, TypeError) as exc:
        raise ToolError(f"数值计算失败：{exc}") from exc
    if isinstance(result, bool) or not isinstance(result, (int, float)):
        raise ToolError("结果不是数字")
    if not math.isfinite(float(result)):
        raise ToolError("结果不是有限数值")
    if abs(float(result)) > 1e100:
        raise ToolError("结果过大")
    if isinstance(result, float) and result.is_integer() and abs(result) < 1e15:
        return int(result)
    return result


def format_number(value: int | float) -> str:
    if isinstance(value, int):
        return str(value)
    if value.is_integer() and abs(value) < 1e15:
        return str(int(value))
    return format(value, ".12g")


# ---------------------------------------------------------------- HTTP helpers


def get_json(url: str, timeout: float = 12.0) -> Any:
    request = Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "knowledge-ark/1.0"},
        method="GET",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read()
    except HTTPError as exc:
        raise ToolError(f"HTTP {exc.code}：{url}") from exc
    except (URLError, TimeoutError, OSError, ValueError) as exc:
        reason = getattr(exc, "reason", exc)
        raise ToolError(f"无法连接 {url}：{reason}") from exc
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ToolError(f"响应不是有效 JSON：{url}") from exc


def _require_text(arguments: dict[str, Any], key: str, max_length: int) -> str:
    value = arguments.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ToolError(f"缺少字符串参数 {key}")
    value = value.strip()
    if len(value) > max_length:
        raise ToolError(f"参数 {key} 过长（最多 {max_length} 个字符）")
    return value


def _optional_int(
    arguments: dict[str, Any], key: str, default: int, minimum: int, maximum: int
) -> int:
    value = arguments.get(key, default)
    if isinstance(value, bool):
        raise ToolError(f"参数 {key} 必须是整数")
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ToolError(f"参数 {key} 必须是整数") from exc
    if number < minimum or number > maximum:
        raise ToolError(f"参数 {key} 必须在 {minimum} 到 {maximum} 之间")
    return number


def build_tool_registry(
    settings: Settings,
    kb: KnowledgeBase,
    evidence_sink: list[dict[str, Any]] | None = None,
) -> ToolRegistry:
    """Register the built-in tools; network tools are enabled explicitly."""

    registry = ToolRegistry()

    def current_time(arguments: dict[str, Any]) -> dict[str, Any]:
        requested = arguments.get("timezone") or settings.timezone
        if not isinstance(requested, str) or len(requested) > 64:
            raise ToolError("timezone 必须是 IANA 时区名称")
        try:
            zone = ZoneInfo(requested)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ToolError(f"找不到时区：{requested}") from exc
        now = datetime.now(zone)
        weekdays = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")
        return {
            "iso": now.isoformat(timespec="seconds"),
            "date": now.strftime("%Y-%m-%d"),
            "time": now.strftime("%H:%M:%S"),
            "weekday": weekdays[now.weekday()],
            "timezone": requested,
        }

    def calculator(arguments: dict[str, Any]) -> dict[str, Any]:
        expression = arguments.get("expression")
        if not isinstance(expression, str):
            raise ToolError("expression 必须是字符串")
        result = safe_calculate(expression)
        return {
            "expression": expression.strip(),
            "result": result,
            "display": format_number(result),
        }

    def local_search(arguments: dict[str, Any]) -> dict[str, Any]:
        query = _require_text(arguments, "query", 300)
        top_k = _optional_int(arguments, "top_k", min(4, settings.top_k), 1, 10)
        hits = kb.search(query, top_k=top_k)
        if evidence_sink is not None:
            evidence_sink.extend(hits)
        return {
            "query": query,
            "hits": [
                {
                    "chunk_id": hit["chunk_id"],
                    "doc_id": hit["doc_id"],
                    "title": hit["title"],
                    "source": hit["source"],
                    "heading": hit["heading"],
                    "text": hit["text"],
                    "score": hit["score"],
                }
                for hit in hits
            ],
        }

    def read_document(arguments: dict[str, Any]) -> dict[str, Any]:
        doc_id = _require_text(arguments, "doc_id", 64)
        offset = _optional_int(arguments, "offset", 0, 0, 100000)
        limit = _optional_int(arguments, "limit", 3, 1, 5)
        try:
            return kb.read_document(doc_id, offset=offset, limit=limit)
        except Exception as exc:
            raise ToolError(str(exc)) from exc

    registry.register(
        ToolSpec(
            name="local_search",
            title="知识库检索",
            description="在本地知识库中做 BM25 + 向量混合检索，返回带出处和分值的片段。",
            input_schema={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "检索问题或关键词"},
                    "top_k": {"type": "integer", "minimum": 1, "maximum": 10},
                },
                "required": ["query"],
            },
            handler=local_search,
        )
    )
    registry.register(
        ToolSpec(
            name="read_document",
            title="阅读资料",
            description="按文档 ID 读取相邻片段，用于核对上下文。",
            input_schema={
                "type": "object",
                "properties": {
                    "doc_id": {"type": "string"},
                    "offset": {"type": "integer", "minimum": 0},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 5},
                },
                "required": ["doc_id"],
            },
            handler=read_document,
        )
    )
    registry.register(
        ToolSpec(
            name="current_time",
            title="当前时间",
            description="获取指定 IANA 时区的当前日期、时间与星期。",
            input_schema={
                "type": "object",
                "properties": {"timezone": {"type": "string", "description": "如 Asia/Shanghai"}},
            },
            handler=current_time,
        )
    )
    registry.register(
        ToolSpec(
            name="calculator",
            title="安全计算器",
            description="计算算术表达式，支持 + - * / // % **、括号和 sqrt/abs/round/min/max；不执行任意 Python 代码。",
            input_schema={
                "type": "object",
                "properties": {"expression": {"type": "string", "description": "如 (1280*0.85+60)/2"}},
                "required": ["expression"],
            },
            handler=calculator,
        )
    )

    if settings.enable_web_search:
        def web_search(arguments: dict[str, Any]) -> dict[str, Any]:
            query = _require_text(arguments, "query", 300)
            if not settings.search_endpoint:
                raise ToolError("已启用联网检索，但未配置 KA_SEARCH_ENDPOINT（SearXNG 兼容地址）")
            separator = "&" if "?" in settings.search_endpoint else "?"
            url = settings.search_endpoint + separator + urlencode(
                {"q": query, "format": "json", "language": "zh-CN", "safesearch": "1"}
            )
            data = get_json(url)
            rows = data.get("results") if isinstance(data, dict) else None
            results = []
            if isinstance(rows, list):
                for row in rows[:5]:
                    if not isinstance(row, dict):
                        continue
                    results.append(
                        {
                            "title": str(row.get("title", "")).strip()[:200],
                            "url": str(row.get("url", "")).strip()[:500],
                            "snippet": str(row.get("content", "")).strip()[:500],
                        }
                    )
            return {"query": query, "results": results}

        registry.register(
            ToolSpec(
                name="web_search",
                title="联网检索",
                description="调用配置的 SearXNG 兼容搜索服务，返回标题、链接与摘要。",
                input_schema={
                    "type": "object",
                    "properties": {"query": {"type": "string"}},
                    "required": ["query"],
                },
                handler=web_search,
                requires_network=True,
            )
        )

    if settings.enable_weather:
        def weather(arguments: dict[str, Any]) -> dict[str, Any]:
            city = _require_text(arguments, "city", 50)
            url = f"{settings.weather_endpoint.rstrip('/')}/{quote(city, safe='')}?format=j1&lang=zh"
            data = get_json(url)
            conditions = data.get("current_condition") if isinstance(data, dict) else None
            if not isinstance(conditions, list) or not conditions:
                raise ToolError(f"没有查到 {city} 的天气")
            current = conditions[0]
            description = ""
            descriptions = current.get("weatherDesc")
            if isinstance(descriptions, list) and descriptions and isinstance(descriptions[0], dict):
                description = str(descriptions[0].get("value", ""))

            def number(key: str) -> float | None:
                try:
                    return float(current.get(key))
                except (TypeError, ValueError):
                    return None

            return {
                "city": city,
                "temperature_c": number("temp_C"),
                "feels_like_c": number("FeelsLikeC"),
                "description": description,
                "humidity_percent": number("humidity"),
                "wind_kmph": number("windspeedKmph"),
                "source": "wttr.in",
            }

        registry.register(
            ToolSpec(
                name="weather",
                title="天气查询",
                description="查询城市当前天气（需要网络，数据源为配置的 wttr.in 兼容服务）。",
                input_schema={
                    "type": "object",
                    "properties": {"city": {"type": "string"}},
                    "required": ["city"],
                },
                handler=weather,
                requires_network=True,
            )
        )

    return registry
