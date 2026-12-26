"""Command-line interface for Knowledge Ark."""

from __future__ import annotations

import argparse
import importlib.util
import json
import platform
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

from . import __version__
from .agent import KnowledgeAgent
from .config import Settings
from .evaluation import evaluate, load_cases
from .knowledge import KnowledgeBase, KnowledgeBaseError
from .loaders import DocumentParseError, UnsupportedFormatError
from .memory import MemoryStore
from .providers import ProviderError
from .text import compact_excerpt


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="knowledge-ark",
        description="知源 Knowledge Ark：本地可运行的 Agent + RAG 企业知识助手",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--data-dir", default=None, help="覆盖索引与会话数据目录（默认 data）")
    parser.add_argument("--docs-dir", default=None, help="覆盖知识库目录（默认 knowledge）")
    subparsers = parser.add_subparsers(dest="command")

    reindex = subparsers.add_parser("reindex", help="扫描知识库并重建索引")
    reindex.add_argument("--force", action="store_true", help="即使文件未变化也强制重建")

    add = subparsers.add_parser("add", help="将一份资料复制进知识库并重建索引")
    add.add_argument("path", help="待导入的本地文件")

    ask = subparsers.add_parser("ask", help="提问并得到带引用的回答")
    ask.add_argument("question", help="你的问题")
    ask.add_argument("--session", default=None, help="会话 ID；提供后启用并保存多轮记忆")
    ask.add_argument("--json", action="store_true", help="输出完整 JSON 响应")

    search = subparsers.add_parser("search", help="只做混合检索，不生成回答")
    search.add_argument("query", help="检索问题或关键词")
    search.add_argument("--top-k", type=int, default=None, help="返回片段数（1-20）")
    search.add_argument("--json", action="store_true", help="输出 JSON")

    documents = subparsers.add_parser("documents", help="列出已索引资料")
    documents.add_argument("--json", action="store_true", help="输出 JSON")

    serve = subparsers.add_parser("serve", help="启动本地网页和 HTTP API")
    serve.add_argument("--host", default=None, help="监听地址（默认 127.0.0.1）")
    serve.add_argument("--port", type=int, default=None, help="监听端口（默认 8765）")
    serve.add_argument("--open", action="store_true", help="启动后自动打开浏览器")

    eval_parser = subparsers.add_parser("eval", help="运行离线评测集")
    eval_parser.add_argument(
        "--cases",
        default="examples/eval/cases.jsonl",
        help="JSONL 评测集路径（默认 examples/eval/cases.jsonl）",
    )
    eval_parser.add_argument("--json", action="store_true", help="在终端输出完整 JSON")
    eval_parser.add_argument("--out", default=None, help="评测报告输出路径")

    doctor = subparsers.add_parser("doctor", help="查看环境、配置与索引状态")
    doctor.add_argument("--json", action="store_true", help="输出 JSON")
    return parser


def _settings(arguments: argparse.Namespace) -> Settings:
    settings = Settings.from_env()
    changes: dict[str, Any] = {}
    if getattr(arguments, "data_dir", None):
        changes["data_dir"] = Path(arguments.data_dir)
    if getattr(arguments, "docs_dir", None):
        changes["docs_dir"] = Path(arguments.docs_dir)
    if getattr(arguments, "host", None):
        changes["host"] = arguments.host
    if getattr(arguments, "port", None) is not None:
        changes["port"] = arguments.port
    return replace(settings, **changes) if changes else settings


def _print_index_errors(errors: list[dict[str, str]]) -> None:
    for item in errors:
        print(f"  警告：{item.get('source', '?')}：{item.get('error', '未知错误')}", file=sys.stderr)


def _print_sources(response: dict[str, Any]) -> None:
    citations = response.get("citations") or []
    if citations:
        print("来源：")
        for citation in citations:
            print(
                f"  [{citation.get('ref', '?')}] 《{citation.get('title', '')}》"
                f" · {citation.get('heading', '')} · {citation.get('source', '')}"
            )
    for warning in response.get("warnings") or []:
        print(f"提示：{warning}")


def _command_reindex(settings: Settings, arguments: argparse.Namespace) -> int:
    kb = KnowledgeBase(settings)
    result = kb.reindex(force=arguments.force)
    if result["changed"]:
        print(f"索引已更新：{result['documents']} 份资料，{result['chunks']} 个片段。")
        print(f"索引文件：{Path(settings.index_file).resolve()}")
    else:
        print(f"索引已是最新：{result['documents']} 份资料，{result['chunks']} 个片段。")
    _print_index_errors(result.get("errors") or [])
    return 0


def _command_add(settings: Settings, arguments: argparse.Namespace) -> int:
    kb = KnowledgeBase(settings)
    result = kb.add_file(arguments.path)
    stats = kb.stats()
    print(f"已导入：{result['source']}")
    print(f"当前知识库：{stats['documents']} 份资料，{stats['chunks']} 个片段。")
    _print_index_errors(stats.get("errors") or [])
    return 0


def _command_ask(settings: Settings, arguments: argparse.Namespace) -> int:
    kb = KnowledgeBase(settings)
    ready = kb.ensure_ready()
    _print_index_errors(ready.get("errors") or [])
    memory = MemoryStore(settings.memory_db)
    agent = KnowledgeAgent(settings, kb, memory)
    use_session = bool(arguments.session)
    response = agent.answer(
        arguments.question,
        session_id=arguments.session,
        persist=use_session,
    )
    if arguments.json:
        print(json.dumps(response, ensure_ascii=False, indent=2))
        return 0
    print(response["answer"])
    print()
    _print_sources(response)
    print(
        f"\n模式：{response['answer_mode']} · 路由：{response['route']} · "
        f"耗时：{response['timing_ms']['total']} ms"
    )
    if use_session:
        print(f"会话：{response['session_id']}（本地 SQLite 已保存）")
    return 0


def _command_search(settings: Settings, arguments: argparse.Namespace) -> int:
    kb = KnowledgeBase(settings)
    ready = kb.ensure_ready()
    _print_index_errors(ready.get("errors") or [])
    hits = kb.search(arguments.query, top_k=arguments.top_k)
    if arguments.json:
        print(json.dumps({"query": arguments.query, "hits": hits}, ensure_ascii=False, indent=2))
        return 0
    if not hits:
        print("没有召回任何片段。")
        return 0
    for rank, hit in enumerate(hits, start=1):
        print(f"[{rank}] 《{hit['title']}》 · {hit['heading']}")
        print(
            f"  来源：{hit['source']} · 片段：{hit['chunk_id']} · 融合分 {hit['score']:.5f}"
            f"（BM25 #{hit['bm25_rank'] if hit['bm25_rank'] is not None else '-'} "
            f"{hit['bm25_score']:.3f} / 向量 #{hit['vector_rank'] if hit['vector_rank'] is not None else '-'} "
            f"{hit['vector_score']:.3f}）"
        )
        print(f"  {compact_excerpt(hit['text'], 180)}")
        print()
    return 0


def _command_documents(settings: Settings, arguments: argparse.Namespace) -> int:
    kb = KnowledgeBase(settings)
    ready = kb.ensure_ready()
    _print_index_errors(ready.get("errors") or [])
    documents = kb.list_documents()
    if arguments.json:
        print(json.dumps({"documents": documents, "stats": kb.stats()}, ensure_ascii=False, indent=2))
        return 0
    if not documents:
        print("知识库中还没有资料。把文件放入 knowledge/ 后运行 reindex。")
        return 0
    for document in documents:
        print(
            f"[{document['id']}] 《{document['title']}》 · {document['loader']} · "
            f"{document['chunks']} 个片段 · {document['source']}"
        )
    print(f"\n共 {len(documents)} 份资料。")
    return 0


def _command_serve(settings: Settings, arguments: argparse.Namespace) -> int:
    from .web.server import serve

    if settings.host not in {"127.0.0.1", "localhost", "::1"}:
        print(
            "提示：网页使用本地演示账号体系，不是公网身份系统；"
            "不要直接暴露到公网，至少先改默认密码并启用 HTTPS。",
            file=sys.stderr,
        )
    serve(settings, open_browser=arguments.open)
    return 0


def _command_eval(settings: Settings, arguments: argparse.Namespace) -> int:
    # Evaluation is the deterministic offline regression suite.  It must not
    # start calling (or waiting for) a real model just because .env is set to
    # one.  Use an extractive copy of the settings; the ordinary ask/serve
    # paths still use the configured model.
    eval_settings = settings.with_overrides(llm_provider="extractive")
    kb = KnowledgeBase(eval_settings)
    ready = kb.ensure_ready()
    _print_index_errors(ready.get("errors") or [])
    cases = load_cases(arguments.cases)
    agent = KnowledgeAgent(eval_settings, kb)
    report = evaluate(agent, cases)
    out_path = Path(arguments.out) if arguments.out else eval_settings.data_dir / "eval_report.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if arguments.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    metrics = report["metrics"]
    print(
        f"评测完成：{metrics['passed']} / {metrics['total']} 通过"
        f"（{metrics['pass_rate']:.1%}）"
    )
    print(
        f"检索命中率 {metrics['retrieval_hit_rate']:.1%} · "
        f"要点命中率 {metrics['term_hit_rate']:.1%} · "
        f"引用覆盖率 {metrics['citation_rate']:.1%} · "
        f"拒答准确率 {metrics['refusal_accuracy']:.1%}"
    )
    print(f"平均耗时 {metrics['avg_latency_ms']} ms")
    print()
    for case in report["cases"]:
        marker = "PASS" if case["passed"] else "FAIL"
        print(f"[{marker}] {case['id']} · {case['question']}")
        if not case["passed"]:
            print(f"       {case['reason']}")
    print(f"\n报告已保存：{out_path.resolve()}")
    return 0 if metrics["passed"] == metrics["total"] else 2


def _command_doctor(settings: Settings, arguments: argparse.Namespace) -> int:
    kb = KnowledgeBase(settings)
    stats = kb.stats()
    has_pypdf = importlib.util.find_spec("pypdf") is not None
    tools = ["local_search", "read_document", "current_time", "calculator"]
    if settings.enable_web_search:
        tools.append("web_search")
    if settings.enable_weather:
        tools.append("weather")
    info = {
        "version": __version__,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "data_dir": str(Path(settings.data_dir).resolve()),
        "docs_dir": str(Path(settings.docs_dir).resolve()),
        "llm_provider": settings.llm_provider,
        "llm_model": settings.llm_model if settings.is_generative else None,
        "llm_label": settings.llm_label,
        "embedding": settings.embedding_label,
        "tools": tools,
        "pypdf_available": has_pypdf,
        "web_auth_enabled": settings.auth_enabled,
        "web_roles": {
            "admin": "老板（可管理资料）",
            "manager": "经理（可管理资料）",
            "employee": "员工（只读资料、可对话）",
        },
        "index": {
            "ready": not kb.needs_reindex,
            "stale_reason": kb.stale_reason,
            "documents": stats["documents"],
            "chunks": stats["chunks"],
        },
    }
    if arguments.json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0
    print(f"知源 Knowledge Ark v{__version__}")
    print(f"Python：{info['python']}（{info['platform']}）")
    print(f"数据目录：{info['data_dir']}")
    print(f"知识目录：{info['docs_dir']}")
    print(f"生成模式：{info['llm_label']}")
    print(f"向量模式：{info['embedding']}")
    print(f"已启用工具：{', '.join(tools)}")
    print(f"PDF 解析（pypdf）：{'可用' if has_pypdf else '未安装（可选）'}")
    print(f"网页登录与角色：{'已启用（老板 / 经理可管理资料，员工只读）' if settings.auth_enabled else '未启用（本地信任模式）'}")
    if info["index"]["ready"]:
        print(f"索引状态：已就绪（{stats['documents']} 份资料，{stats['chunks']} 个片段）")
    else:
        print(f"索引状态：需要重建（{kb.stale_reason or '尚未建立'}）")
    for item in stats.get("errors") or []:
        print(f"索引警告：{item.get('source')}：{item.get('error')}")
    return 0


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(errors="replace")
            sys.stderr.reconfigure(errors="replace")
        except Exception:
            pass
    parser = build_parser()
    arguments = parser.parse_args(argv)
    if not arguments.command:
        parser.print_help()
        return 0
    try:
        settings = _settings(arguments)
        commands = {
            "reindex": _command_reindex,
            "add": _command_add,
            "ask": _command_ask,
            "search": _command_search,
            "documents": _command_documents,
            "serve": _command_serve,
            "eval": _command_eval,
            "doctor": _command_doctor,
        }
        return int(commands[arguments.command](settings, arguments))
    except (KnowledgeBaseError, ProviderError, DocumentParseError, UnsupportedFormatError, ValueError, FileNotFoundError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        if isinstance(exc, ProviderError):
            print("提示：检查模型服务是否启动；或把关掉 KA_LLM_PROVIDER / KA_EMBEDDING_PROVIDER 回退到离线模式。", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n已停止。", file=sys.stderr)
        return 130
