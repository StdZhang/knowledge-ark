from __future__ import annotations

import json
import re
import unittest

from knowledge_ark.agent import KnowledgeAgent
from knowledge_ark.conversation import (
    detect_chat_intent,
    has_service_voice,
    is_general_conversation,
    looks_like_internal_question,
    offline_chat_reply,
    polish_chat_reply,
)
from knowledge_ark.providers import ProviderError

from tests.helpers import make_kb, workspace
from tests.test_agent import ScriptedLLM, action, final

LEAVE = (
    "# 员工假期制度\n\n## 年假\n员工入职满一年后，每年享有 5 天年假。\n\n"
    "## 病假\n员工每年享有 10 天带薪病假。\n"
)


class ConversationRoutingTests(unittest.TestCase):
    def test_small_talk_intents(self) -> None:
        expected = {
            "你好！": "greeting",
            "早上好呀": "greeting",
            "谢谢你": "thanks",
            "再见啦": "goodbye",
            "最近怎么样？": "wellbeing",
            "你能做什么？": "identity",
            "讲个笑话吧": "joke",
            "我今天有点累，心情不好": "mood",
            "今天有点累": "mood",
            "夸夸我吧": "encourage",
            "推荐一下午饭吃什么": "food",
            "周末去哪玩比较好": "leisure",
            "陪我聊聊天吧": "chat",
            "hello": "greeting",
            "thanks a lot": "thanks",
        }
        for question, intent in expected.items():
            with self.subTest(question=question):
                detected = detect_chat_intent(question)
                self.assertIsNotNone(detected)
                self.assertEqual(detected["intent"], intent)
        self.assertEqual(detect_chat_intent("我叫小明，很高兴认识你")["name"], "小明")
        self.assertIsNone(detect_chat_intent("谢谢你，那年假有几天？"))
        self.assertIsNone(detect_chat_intent("公司午饭时间是几点？"))
        self.assertIsNone(detect_chat_intent("周末要加班吗？"))
        self.assertIsNone(detect_chat_intent("员工手册里有什么？"))

    def test_internal_vs_general_classification(self) -> None:
        self.assertTrue(looks_like_internal_question("CEO 的生日是哪一天？"))
        self.assertTrue(looks_like_internal_question("外卖报销标准是多少？"))
        self.assertTrue(looks_like_internal_question("公司是否在火星设有研发中心？"))
        self.assertFalse(looks_like_internal_question("李白是谁？"))
        self.assertFalse(looks_like_internal_question("推荐一本好书"))
        self.assertTrue(is_general_conversation("李白是谁？"))
        self.assertFalse(looks_like_internal_question("老板让我周末加班，我该怎么拒绝？"))
        self.assertTrue(is_general_conversation("老板让我周末加班，我该怎么拒绝？"))
        self.assertTrue(looks_like_internal_question("老板让我周末加班，公司制度怎么规定？"))
        self.assertFalse(is_general_conversation("公司是否在火星设有研发中心？"))
        self.assertFalse(is_general_conversation("   "))

    def test_service_voice_detection(self) -> None:
        for text in (
            "你好！有什么可以帮助你的吗？",
            "您好，请问有什么可以帮您的？",
            "希望这些信息对您有所帮助。",
            "好的，我来给你讲个笑话。",
            "How can I help you today?",
        ):
            self.assertTrue(has_service_voice(text), text)
        for text in (
            "你好呀！今天想聊点什么？",
            "好的，我帮你查一下。",
            "李白是唐代诗人，被称为诗仙。",
            "没事。",
        ):
            self.assertFalse(has_service_voice(text), text)
        self.assertEqual(
            polish_chat_reply("好的，我来给你讲个笑话。有一只乌龟去参加比赛。"),
            "有一只乌龟去参加比赛。",
        )
        self.assertEqual(polish_chat_reply("知源：在呢。怎么了？"), "在呢。怎么了？")
        self.assertEqual(polish_chat_reply("好的，我帮你查一下。"), "好的，我帮你查一下。")

    def test_offline_replies_are_short_and_not_refusals(self) -> None:
        reply = offline_chat_reply({"intent": "greeting"}, "早上好呀")
        self.assertIn("早", reply)
        self.assertNotIn("很高兴见到你", reply)
        self.assertNotIn("！", reply)
        self.assertNotIn("没有足够依据", reply)
        mood = offline_chat_reply({"intent": "mood"}, "我今天有点累")
        self.assertIn("累", mood)
        self.assertLess(len(mood), 45)
        self.assertNotIn("不容易", mood)
        self.assertNotIn("不会编造", mood)
        self.assertIn("小明", offline_chat_reply({"intent": "name_intro", "name": "小明"}, "我叫小明"))
        weather = offline_chat_reply({"intent": "general"}, "今天天气怎么样")
        self.assertIn("天气", weather)
        self.assertTrue("离线" in weather or "没联网" in weather)

    def test_offline_replies_avoid_customer_service_voice(self) -> None:
        samples = [
            {"intent": "greeting"},
            {"intent": "thanks"},
            {"intent": "goodbye"},
            {"intent": "identity"},
            {"intent": "joke"},
            {"intent": "mood"},
            {"intent": "encourage"},
            {"intent": "food"},
            {"intent": "leisure"},
            {"intent": "chat"},
            {"intent": "general"},
        ]
        for intent in samples:
            with self.subTest(intent=intent["intent"]):
                reply = offline_chat_reply(intent, "你好，我想问问")
                self.assertTrue(reply)
                self.assertNotIn("！", reply)
                self.assertNotIn("很高兴为您", reply)
                self.assertNotIn("随时为您", reply)
                self.assertNotIn("啦", reply)
                self.assertLessEqual(len(reply), 70)
        tired = offline_chat_reply({"intent": "mood"}, "今天加班好累")
        self.assertLessEqual(len(tired), 45)
        thanks = offline_chat_reply({"intent": "thanks"}, "谢谢你")
        self.assertIn(thanks, {"没事。", "不客气。", "能帮上就好。"})
        english = offline_chat_reply({"intent": "greeting"}, "hello")
        self.assertRegex(english, r"^(Hey|Hi|Morning|Evening)")
        self.assertIsNone(re.search(r"[\u4e00-\u9fff]", english))


class ConversationAgentTests(unittest.TestCase):
    def test_offline_agent_chats_normally_and_keeps_policy_guardrails(self) -> None:
        with workspace("conversation-offline") as root:
            settings, kb = make_kb(root, {"leave.md": LEAVE})
            agent = KnowledgeAgent(settings, kb)
            greeting = agent.answer("你好！", session_id="chat-demo")
            self.assertEqual(greeting["route"], "chat")
            self.assertEqual(greeting["answer_mode"], "offline_chat")
            self.assertTrue(greeting["answer"])
            self.assertNotIn("！", greeting["answer"])
            self.assertNotIn("没有足够依据", greeting["answer"])
            self.assertEqual(greeting["citations"], [])
            self.assertEqual(greeting["trace"][0]["kind"], "intent")
            self.assertFalse(any(step["kind"] == "retrieve" for step in greeting["trace"]))
            self.assertEqual(len(agent.memory.get_history("chat-demo", owner_id="local")), 2)

            thanks = agent.answer("谢谢你", session_id="chat-demo")
            self.assertEqual(thanks["route"], "chat")
            self.assertIn(thanks["answer"], {"没事。", "不客气。", "能帮上就好。"})

            general = agent.answer("李白是谁？", persist=False)
            self.assertEqual(general["route"], "chat")
            self.assertEqual(general["answer_mode"], "offline_chat")
            self.assertIn("离线", general["answer"])
            self.assertIn("没接模型", general["answer"])
            self.assertNotIn("不会编造", general["answer"])

            polite = agent.answer("谢谢你，那年假有几天？", persist=False)
            self.assertEqual(polite["route"], "rag")
            self.assertIn("5 天", polite["answer"])

            boundary = agent.answer("公司是否在火星设有研发中心？", persist=False)
            self.assertEqual(boundary["route"], "insufficient")
            company_food = agent.answer("公司午饭时间是几点？", persist=False)
            self.assertEqual(company_food["route"], "insufficient")

    def test_llm_chat_is_natural_and_does_not_require_citations(self) -> None:
        with workspace("conversation-llm") as root:
            settings, kb = make_kb(root, {"leave.md": LEAVE}, llm_provider="ollama")
            fake = ScriptedLLM(["你好呀！今天想聊点什么？"])
            agent = KnowledgeAgent(settings, kb, llm=fake)
            response = agent.answer("你好！", persist=False)
            self.assertEqual(response["route"], "chat")
            self.assertEqual(response["answer_mode"], "llm_chat")
            self.assertEqual(response["citations"], [])
            self.assertIn("你好呀", response["answer"])
            self.assertEqual(len(fake.calls), 1)
            self.assertFalse(fake.calls[0]["json_mode"])
            messages = fake.calls[0]["messages"]
            self.assertEqual(messages[0]["role"], "system")
            self.assertIn("这是日常对话", messages[0]["content"])
            self.assertIn("不要用客服腔", messages[0]["content"])
            self.assertEqual(messages[-1], {"role": "user", "content": "你好！"})
            self.assertFalse(any(step["kind"] == "retrieve" for step in response["trace"]))

            joke = agent.answer("讲个笑话吧", persist=False)
            self.assertEqual(joke["route"], "chat")
            self.assertEqual(joke["answer_mode"], "offline_chat")
            self.assertEqual(len(fake.calls), 1)
            self.assertTrue(joke["answer"])

            general_fake = ScriptedLLM(["李白是唐代诗人，被称为“诗仙”。"])
            general_agent = KnowledgeAgent(settings, kb, llm=general_fake)
            general = general_agent.answer("李白是谁？", persist=False)
            self.assertEqual(general["route"], "chat")
            self.assertEqual(general["answer_mode"], "llm_chat")
            self.assertIn("诗仙", general["answer"])
            self.assertEqual(general["citations"], [])
            system_prompt = general_fake.calls[0]["messages"][0]["content"]
            self.assertIn("一般话题", system_prompt)
            self.assertIn("不用声明", system_prompt)
            self.assertNotIn("知识库暂无内部资料", system_prompt)
            self.assertEqual(general_fake.calls[0]["messages"][-1]["content"], "李白是谁？")

    def test_llm_chat_failure_falls_back_to_offline_reply(self) -> None:
        with workspace("conversation-error") as root:
            settings, kb = make_kb(root, {"leave.md": LEAVE}, llm_provider="ollama")
            agent = KnowledgeAgent(settings, kb, llm=ScriptedLLM([ProviderError("model down")]))
            response = agent.answer("你好", persist=False)
            self.assertEqual(response["route"], "chat")
            self.assertEqual(response["answer_mode"], "offline_chat")
            self.assertTrue(response["answer"])
            self.assertNotIn("！", response["answer"])
            self.assertTrue(any("回退离线小对话" in warning for warning in response["warnings"]))

    def test_service_voice_llm_reply_is_replaced_by_offline_template(self) -> None:
        with workspace("conversation-tone") as root:
            settings, kb = make_kb(root, {"leave.md": LEAVE}, llm_provider="ollama")
            fake = ScriptedLLM(["您好！有什么可以帮助您的吗？"])
            agent = KnowledgeAgent(settings, kb, llm=fake)
            response = agent.answer("你好！", persist=False)
            self.assertEqual(response["route"], "chat")
            self.assertEqual(response["answer_mode"], "offline_chat")
            self.assertEqual(len(fake.calls), 1)
            self.assertNotIn("可以帮助", response["answer"])
            self.assertFalse(has_service_voice(response["answer"]))
            self.assertTrue(any("客服腔" in step["detail"] for step in response["trace"]))
            self.assertEqual(response["warnings"], [])

    def test_internal_unknown_question_still_uses_agent_or_refusal_not_chat(self) -> None:
        with workspace("conversation-guard") as root:
            settings, kb = make_kb(root, None, llm_provider="ollama", max_steps=3)
            fake = ScriptedLLM(
                [
                    action("local_search", {"query": "火星研发中心"}, reason="先查知识库"),
                    final("没有足够资料确认，不能编造。"),
                ]
            )
            agent = KnowledgeAgent(settings, kb, llm=fake)
            response = agent.answer("公司是否在火星设有研发中心？", persist=False)
            self.assertEqual(response["route"], "agent")
            self.assertEqual(response["answer_mode"], "llm_agent")
            self.assertNotEqual(response["route"], "chat")


if __name__ == "__main__":
    unittest.main()
