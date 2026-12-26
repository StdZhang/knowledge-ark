from __future__ import annotations

import copy
import json
import unittest

from knowledge_ark.agent import (
    KnowledgeAgent,
    _citations_from_evidence,
    compose_extractive_answer,
    detect_direct_intent,
    parse_react_json,
)
from knowledge_ark.providers import ProviderError

from tests.helpers import make_kb, workspace

LEAVE = (
    "# 员工假期制度\n\n## 年假\n员工入职满一年后，每年享有 5 天年假。年假不结转至下一自然年。\n\n"
    "## 病假\n员工每年享有 10 天带薪病假。\n"
)
TRAVEL = "# 差旅制度\n\n## 住宿\n北京、上海、广州、深圳等一线城市住宿费上限为每晚 600 元。\n"


class ScriptedLLM:
    label = "scripted"

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def chat(self, messages, json_mode=False):
        self.calls.append(
            {"messages": copy.deepcopy(messages), "json_mode": json_mode}
        )
        if not self.responses:
            raise AssertionError("ScriptedLLM ran out of responses")
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def action(name: str, input_value: dict, reason: str = "test") -> str:
    return json.dumps({"reason": reason, "action": name, "input": input_value}, ensure_ascii=False)


def final(answer_text: str) -> str:
    return json.dumps(
        {"reason": "已有足够信息", "action": "final", "input": {"answer": answer_text}},
        ensure_ascii=False,
    )


class ExtractiveAgentTests(unittest.TestCase):
    def test_extractive_rag_response_shape(self) -> None:
        with workspace("agent-rag") as root:
            settings, kb = make_kb(root, {"leave.md": LEAVE, "travel.md": TRAVEL})
            agent = KnowledgeAgent(settings, kb)
            response = agent.answer("员工入职满一年后，每年有几天年假？", persist=False)
            self.assertEqual(response["route"], "rag")
            self.assertEqual(response["answer_mode"], "extractive_rag")
            self.assertIn("5 天", response["answer"])
            self.assertIn("[1]", response["answer"])
            self.assertGreaterEqual(len(response["citations"]), 1)
            self.assertEqual(response["citations"][0]["ref"], 1)
            self.assertEqual(response["citations"][0]["source"], "leave.md")
            self.assertTrue(response["retrieval"]["sufficient"])
            self.assertEqual(response["trace"][0]["kind"], "retrieve")
            self.assertEqual(response["trace"][-1]["kind"], "answer")
            self.assertIsNone(response["session_id"])
            self.assertEqual(agent.memory.session_count(), 0)
            self.assertGreater(response["timing_ms"]["total"], 0)
            self.assertEqual(response["evidence"][0]["ref"], 1)

    def test_persistence_and_followup_rewrite(self) -> None:
        with workspace("agent-memory") as root:
            settings, kb = make_kb(root, {"leave.md": LEAVE})
            agent = KnowledgeAgent(settings, kb)
            first = agent.answer("员工入职满一年后，每年有几天年假？", session_id="study-1")
            self.assertEqual(first["session_id"], "study-1")
            self.assertEqual(len(agent.memory.get_session("study-1")["messages"]), 2)
            second = agent.answer("那病假呢？", session_id="study-1")
            self.assertIn("年假", second["resolved_query"])
            self.assertEqual(second["route"], "rag")
            self.assertIn("10 天", second["answer"])
            self.assertTrue(second["answer"].splitlines()[1].startswith("- 员工每年享有 10 天"))
            self.assertEqual(second["session_id"], "study-1")
            session = agent.memory.get_session("study-1")
            self.assertEqual(len(session["messages"]), 4)
            self.assertEqual(session["messages"][-1]["meta"]["answer_mode"], "extractive_rag")
            self.assertEqual(agent.answer("年假有几天？", persist=False)["session_id"], None)

    def test_refuses_when_evidence_is_insufficient(self) -> None:
        with workspace("agent-refuse") as root:
            settings, kb = make_kb(root, {"leave.md": LEAVE})
            agent = KnowledgeAgent(settings, kb)
            response = agent.answer("公司是否在火星设有研发中心？", persist=False)
            self.assertEqual(response["route"], "insufficient")
            self.assertEqual(response["answer_mode"], "insufficient")
            self.assertEqual(response["citations"], [])
            self.assertIn("没找到", response["answer"])
            self.assertIn("不乱猜", response["answer"])
            self.assertNotIn("建议：", response["answer"])
            self.assertFalse(response["retrieval"]["sufficient"])
            self.assertEqual(response["trace"][-1]["label"], "证据不足，拒绝猜测")

    def test_direct_calculator_and_time_tools(self) -> None:
        with workspace("agent-tools") as root:
            settings, kb = make_kb(root, {"leave.md": LEAVE})
            agent = KnowledgeAgent(settings, kb)
            calc = agent.answer("请计算 (1280 * 0.85 + 60) / 2 等于多少？", persist=False)
            self.assertEqual(calc["route"], "agent")
            self.assertEqual(calc["answer_mode"], "extractive_agent")
            self.assertIn("574", calc["answer"])
            action_trace = [step for step in calc["trace"] if step["kind"] == "action"]
            self.assertEqual(action_trace[0]["data"]["tool"], "calculator")
            self.assertEqual(action_trace[0]["data"]["reason"], "离线规则规划器识别到明确的工具需求")
            self.assertEqual(calc["citations"], [])

            current = agent.answer("现在几点了？", persist=False)
            self.assertEqual(current["route"], "agent")
            self.assertIn("当前时间是", current["answer"])
            self.assertIn("Asia/Shanghai", current["answer"])
            self.assertEqual(
                [step for step in current["trace"] if step["kind"] == "action"][0]["data"]["tool"],
                "current_time",
            )

    def test_invalid_question_input(self) -> None:
        with workspace("agent-invalid") as root:
            settings, kb = make_kb(root, {"leave.md": LEAVE})
            agent = KnowledgeAgent(settings, kb)
            for bad in ["", "   ", "x" * 4001]:
                with self.assertRaises(ValueError):
                    agent.answer(bad, persist=False)
            with self.assertRaises(ValueError):
                agent.answer(123, persist=False)  # type: ignore[arg-type]


class LLMAgentTests(unittest.TestCase):
    def test_grounded_llm_answer_is_citation_checked(self) -> None:
        with workspace("agent-llm-rag") as root:
            settings, kb = make_kb(root, {"leave.md": LEAVE}, llm_provider="ollama")
            fake = ScriptedLLM(["员工入职满一年后享有 5 天年假 [1]。"])
            agent = KnowledgeAgent(settings, kb, llm=fake)
            response = agent.answer("员工入职满一年后，每年有几天年假？", persist=False)
            self.assertEqual(response["route"], "rag")
            self.assertEqual(response["answer_mode"], "llm_rag")
            self.assertEqual(response["citations"][0]["ref"], 1)
            self.assertIn("生成式 RAG 作答", [step["label"] for step in response["trace"]])
            self.assertEqual(len(fake.calls), 1)
            self.assertFalse(fake.calls[0]["json_mode"])
            call = fake.calls[0]["messages"]
            self.assertEqual(call[0]["role"], "system")
            self.assertIn("INSUFFICIENT", call[0]["content"])
            self.assertIn("【资料】", call[-1]["content"])
            self.assertIn("[1]", call[-1]["content"])
            self.assertIn("员工入职满一年后", call[-1]["content"])

    def test_invalid_or_missing_citation_falls_back_to_extractive(self) -> None:
        with workspace("agent-llm-invalid") as root:
            settings, kb = make_kb(root, {"leave.md": LEAVE}, llm_provider="ollama")
            fake = ScriptedLLM(["年假是 5 天 [9]。"])
            agent = KnowledgeAgent(settings, kb, llm=fake)
            response = agent.answer("员工入职满一年后，每年有几天年假？", persist=False)
            self.assertEqual(response["route"], "rag_fallback")
            self.assertEqual(response["answer_mode"], "extractive_fallback")
            self.assertTrue(response["warnings"])
            self.assertIn("引用", response["warnings"][0])
            self.assertIn("5 天", response["answer"])
            self.assertEqual(response["citations"][0]["ref"], 1)
            self.assertEqual(len(fake.calls), 1)

    def test_llm_insufficient_triggers_multi_step_react_tool_loop(self) -> None:
        with workspace("agent-react") as root:
            settings, kb = make_kb(root, {"leave.md": LEAVE}, llm_provider="ollama", max_steps=4)
            fake = ScriptedLLM(
                [
                    "INSUFFICIENT",
                    action("calculator", {"expression": "5+3"}, reason="需要计算总天数"),
                    final("5 天加上 3 天一共是 8 天。"),
                ]
            )
            agent = KnowledgeAgent(settings, kb, llm=fake)
            response = agent.answer("年假 5 天加上 3 天，一共多少天？", persist=False)
            self.assertEqual(response["route"], "agent")
            self.assertEqual(response["answer_mode"], "llm_agent")
            self.assertIn("8 天", response["answer"])
            self.assertEqual(len(fake.calls), 3)
            self.assertEqual([call["json_mode"] for call in fake.calls], [False, True, True])
            action_steps = [step for step in response["trace"] if step["kind"] == "action"]
            self.assertEqual(len(action_steps), 1)
            self.assertEqual(action_steps[0]["data"]["tool"], "calculator")
            self.assertEqual(action_steps[0]["data"]["reason"], "需要计算总天数")
            self.assertIn("8", action_steps[0]["data"]["observation"])
            self.assertIn("【观察】", fake.calls[2]["messages"][-1]["content"])
            self.assertIn("8", fake.calls[2]["messages"][-1]["content"])
            self.assertEqual(response["citations"], [])

    def test_provider_error_falls_back_to_valid_offline_path(self) -> None:
        with workspace("agent-llm-error") as root:
            settings, kb = make_kb(root, {"leave.md": LEAVE}, llm_provider="ollama")
            fake = ScriptedLLM([ProviderError("connection refused")])
            agent = KnowledgeAgent(settings, kb, llm=fake)
            response = agent.answer("员工入职满一年后，每年有几天年假？", persist=False)
            self.assertEqual(response["answer_mode"], "extractive_fallback")
            self.assertEqual(response["route"], "rag_fallback")
            self.assertTrue(any("回退" in warning for warning in response["warnings"]))
            self.assertIn("5 天", response["answer"])

            calc_fake = ScriptedLLM([ProviderError("connection refused")])
            calc_agent = KnowledgeAgent(settings, kb, llm=calc_fake)
            calc = calc_agent.answer("请计算 2+3 等于多少？", persist=False)
            self.assertEqual(calc["answer_mode"], "extractive_agent")
            self.assertEqual(calc["route"], "agent")
            self.assertIn("5", calc["answer"])
            self.assertTrue(calc["warnings"])

    def test_tool_evidence_is_attached_to_final_answer(self) -> None:
        with workspace("agent-local-search") as root:
            settings, kb = make_kb(root, {"leave.md": LEAVE}, llm_provider="ollama", max_steps=4)
            fake = ScriptedLLM(
                [
                    "INSUFFICIENT",
                    action("local_search", {"query": "年假"}, reason="再查一次知识库"),
                    final("员工入职满一年后享有 5 天年假。"),
                ]
            )
            agent = KnowledgeAgent(settings, kb, llm=fake)
            response = agent.answer("年假 5 天加上 3 天，一共多少天？", persist=False)
            self.assertEqual(response["route"], "agent")
            self.assertEqual(response["answer_mode"], "llm_agent")
            self.assertGreaterEqual(len(response["citations"]), 1)
            self.assertIn("参考资料（来自工具检索）", response["answer"])
            self.assertIn("5 天", response["answer"])

    def test_max_steps_and_repeated_invalid_json_end_safely(self) -> None:
        with workspace("agent-max-steps") as root:
            settings, kb = make_kb(root, None, llm_provider="ollama", max_steps=2)
            fake = ScriptedLLM(
                [
                    action("calculator", {"expression": "1+1"}),
                    action("calculator", {"expression": "2+2"}),
                ]
            )
            agent = KnowledgeAgent(settings, kb, llm=fake)
            response = agent.answer("处理这个公司任务", persist=False)
            self.assertEqual(response["answer_mode"], "max_steps")
            self.assertEqual(response["route"], "max_steps")
            self.assertEqual(len(fake.calls), 2)
            self.assertIn("最大推理步数", response["answer"])
            self.assertTrue(response["warnings"])

            invalid_fake = ScriptedLLM(["这不是 JSON", "仍然不是 JSON"])
            invalid_agent = KnowledgeAgent(settings, kb, llm=invalid_fake)
            invalid = invalid_agent.answer("处理公司另一个任务", persist=False)
            self.assertEqual(invalid["answer_mode"], "max_steps")
            self.assertEqual(len(invalid_fake.calls), 2)
            self.assertTrue(any(step["kind"] == "warning" for step in invalid["trace"]))

    def test_unknown_tool_becomes_an_observation_and_can_recover(self) -> None:
        with workspace("agent-unknown-tool") as root:
            settings, kb = make_kb(root, None, llm_provider="ollama", max_steps=4)
            fake = ScriptedLLM(
                [
                    action("does_not_exist", {}, reason="误选工具"),
                    final("当前无法完成，但已安全停止。"),
                ]
            )
            agent = KnowledgeAgent(settings, kb, llm=fake)
            response = agent.answer("测试公司的未知工具", persist=False)
            self.assertEqual(response["answer_mode"], "llm_agent")
            self.assertTrue(any(step["kind"] == "warning" for step in response["trace"]))
            self.assertIn("未知工具", fake.calls[1]["messages"][-1]["content"])


class AgentHelperTests(unittest.TestCase):
    def test_parse_react_json_tolerates_fences_and_rejects_garbage(self) -> None:
        parsed = parse_react_json('```json\n{"action":"final","input":{"answer":"ok"}}\n```')
        self.assertEqual(parsed["action"], "final")
        with self.assertRaises(ValueError):
            parse_react_json("no object here")
        with self.assertRaises(ValueError):
            parse_react_json("[1, 2, 3]")

    def test_direct_intent_detection(self) -> None:
        self.assertEqual(
            detect_direct_intent("请计算 (1280 * 0.85 + 60) / 2 等于多少？", {"calculator"})["action"],
            "calculator",
        )
        self.assertIsNone(detect_direct_intent("现在是 2026-12-26 吗？", {"calculator"}))
        self.assertEqual(detect_direct_intent("现在几点了？", {"current_time"})["action"], "current_time")
        weather = detect_direct_intent("今天北京天气怎么样？", {"weather"})
        self.assertEqual(weather, {"action": "weather", "input": {"city": "北京"}})
        self.assertIsNone(detect_direct_intent("随便聊聊", {"calculator", "current_time"}))

    def test_citation_helpers_and_compose_fallback(self) -> None:
        hits = [
            {"chunk_id": "a", "title": "A", "heading": "h", "text": "年假为 5 天。", "ref": None},
            {"chunk_id": "a", "title": "A", "heading": "h", "text": "年假为 5 天。", "ref": None},
            {"chunk_id": "b", "title": "B", "heading": "h", "text": "病假为 10 天。", "ref": None},
        ]
        citations = _citations_from_evidence(hits)
        self.assertEqual([item["ref"] for item in citations], [1, 2])
        self.assertEqual(len(citations), 2)
        answer, used = compose_extractive_answer("年假有几天？", hits)
        self.assertIn("5 天", answer)
        self.assertEqual(len(used), 1)
        self.assertEqual(compose_extractive_answer("不存在的关键词", hits), ("", []))


if __name__ == "__main__":
    unittest.main()
