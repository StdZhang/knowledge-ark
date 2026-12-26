---
name: enterprise-knowledge-agent
description: 面向本地私有知识库的 Agent + RAG 与日常对话工作流。用于企业内部制度、产品资料和项目文档问答（回答可回到原文、证据不足时明确拒答），也用于问候、情绪陪伴、笑话和日常话题；支持老板/经理管理资料、员工只读查看全文的本地角色权限，并按需调用时间、计算、文档阅读、联网检索或天气工具。
---

# 企业知识库 Agent（知源 Knowledge Ark）

## 何时使用

- 用户询问企业内部制度、流程、产品资料或项目文档，并希望答案有出处。
- 用户只是想打个招呼、说声谢谢、聊聊心情、听个笑话或问点日常话题——这时应自然聊天，**不要**用“知识库证据不足”拒答。
- 用户需要换个说法提问（同义改写、口语化问法）；先让同义/数字规范化层处理，仍无依据再调用工具或拒答。
- 用户要查看资料全文或上传/管理资料；网页端先登录，按角色控制权限。
- 用户的问题资料里没有答案时，不要硬凑；在网页端把它作为员工问题收集并转给经理。经理答不了转老板；反复被问的问题可补充成 FAQ 资料，下次由 RAG 引用回答。
- 当前工作区已用 llama.cpp + Qwen2.5-3B-Instruct（Q4_K_M）真实验证开放对话、RAG、拒答与计算工具；先启动 `.\scripts\run-local-model.cmd`。拿到不含 `.env` / `local_models` 的 zip 时，先配置自己的 Ollama 或 OpenAI 兼容服务；默认离线模式使用短句模板和抽取式回答。

## 输入与边界

- 知识目录默认为 `knowledge/`，支持 Markdown、TXT、CSV、TSV、JSON、HTML、DOCX、XLSX、PPTX、PDF。PDF 需要可选依赖 `pypdf`。
- 默认只在本机运行，不向任何远程服务发送资料；只有显式配置模型或启用网络工具才会访问外部服务。
- 不执行任意 Python 代码。`calculator` 只是通过 AST 白名单求值的算术工具。
- 网页端默认启用本地账号：`admin`（老板）、`manager`（经理）、`employee`（员工）。**老板/经理**可上传、删除资料和重建索引；**员工**可对话、检索问答、查看资料全文，但不能管理资料，也看不到他人的会话。命令行 `ask` / `reindex` 按本机可信用户处理。
- 示例公司“星禾科技”和全部制度均为虚构演示数据，不应作为真实法律、财务或人事依据。

## 工作流

1. 确认资料已经放在 `knowledge/`（或 `KA_DOCS_DIR` 指向的目录）。
2. 建立或刷新索引：
   - Windows：`.\scripts\run.cmd reindex --force`
   - 其他平台：`sh scripts/run.sh reindex --force`
3. 先做问题分流：
   - 纯日常对话（你好、谢谢、讲个笑话、今天有点累）：走 `chat` 路径，不必检索；
   - 内部制度/流程/数据：先用同义规范化与混合检索（BM25 + 向量，RRF）；
   - 需要计算/时间/天气/联网：进入有界 ReAct 工具循环；
   - 只有非内部的一般性话题在检索不足时，才切换为通用对话；内部问题仍拒答，不硬答。
   - 网页端员工内部问题答不了时（`route=insufficient` / `max_steps`）：记录分类与问题、创建或并入经理工单；经理可在问题看板回复或转老板，老板答复后员工在「我的提问」看到；达到高频阈值可发布为 FAQ 文档。
4. 命令示例：
   - 查看证据：`.\scripts\run.cmd search "问题关键词"`
   - 完整回答：`.\scripts\run.cmd ask "用户问题" --json`
   - 正常聊天：`.\scripts\run.cmd ask "你好！"`
   - 换问法：`.\scripts\run.cmd ask "在北京出差住酒店，一晚最多能报多少钱？" --json`
5. 真实模型：当前 `.env` 指向本机 `http://127.0.0.1:8080/v1`，先运行 `.\scripts\run-local-model.cmd` 启动 llama-server；Ollama/vLLM 也可按配置接入。`run.cmd eval` 会强制离线抽取，不等待模型。
6. 如需多轮记忆，在 `ask` 上传入 `--session <id>`；Web 端自动保存并按当前用户隔离会话。
7. 需要界面时运行 `.\scripts\run.cmd serve`，默认地址为 `http://127.0.0.1:8765`，登录后按角色使用。

## Agent 作答规则

1. 日常寒暄与情绪倾诉用短、自然、像同事的口语回应（一般 1–3 句）；不要用“很高兴为您服务”“有什么可以帮助你的吗”等客服腔，不要每句感叹号、每次都追问或动辄长篇说教。不要强行引用内部资料，也不要说“知识库没有依据”来拒绝闲聊。
2. 涉及公司制度、员工、流程、数字等内部事实时，先用同义规范化与混合检索；只把 `citations` / `evidence` 里的文本当作业务事实依据。
3. 内部问题证据不足时保留 `route: "insufficient"` 与 `answer_mode: "insufficient"`，使用简短自然的拒答（“手头的资料里没找到相关内容，我就不乱猜了……”），不补全不存在的条款，也不让通用聊天模型猜测内部规定。模型已判 `INSUFFICIENT` 且不需要计算/时间/联网时，直接短拒答，不反复检索。
4. 生成式 RAG 回答必须通过本地引用校验：至少包含一个 `[编号]`，且编号必须落在本次召回片段范围内；校验失败就回退离线抽取模式。
5. 需要计算、当前时间、天气或联网信息时，由 ReAct 循环选择工具；简短决策摘要、工具输入与观察都写入 `trace`。
6. 不要展示或索取隐藏思维链。`reason` 只应是一句可审计的决策摘要。
7. 权限：绝不把管理接口暴露给员工角色；即使界面上没有按钮，也要在服务端以 401/403 强制校验。不要读取或继续其他用户的会话。
8. 含“老板/加班”等词的**个人吐槽或求助**（如“老板让我周末加班，我该怎么拒绝？”）可走闲聊建议；真正询问公司制度/流程的仍走 RAG。优先使用真实模型；若模型输出带客服腔，换成离线短句；小模型现编笑话不可靠时直接用本地短笑话库。
9. 问题闭环的铁律：**不要为了“答出来”编造内部事实**；不确定就短拒答并转人工。分类/工单/回复/升级/发布权限由服务端校验：员工只能看自己的「我的提问」；问题看板、回复、转老板、发布 FAQ 仅经理/老板可调用。只有员工网页提问会建单，经理/老板自己的提问、闲聊和通用知识不建单。

## 输出约定

`ask --json` 返回一个对象，关键字段：

- `answer`：最终回答；引用编号 `[1]` 对应 `citations[0]`。
- `answer_mode`：`extractive_rag`、`llm_rag`、`extractive_agent`、`llm_agent`、`extractive_fallback`、`offline_chat`、`llm_chat`、`insufficient` 或 `max_steps`。
- `route`：`rag`、`agent`、`chat`、`insufficient`、`rag_fallback` 或 `max_steps`。
- `citations`：被回答直接引用的证据；`evidence`：本次召回的全部片段。`route=chat` 时 `citations=[]` 属于正常情况。
- `trace`：检索、意图识别、模型判定、工具调用、最终作答及其耗时。
- `warnings`：例如模型不可用时的回退原因。
- `retrieval`：关键词覆盖、词组覆盖、是否充分与召回数量；纯日常对话不检索，覆盖为 0，`reason` 会说明“不检索知识库”。
- 网页端员工问题结果还可能带 `question_category`（`key`/`label`，9 类之一）和 `question_ticket`（工单 `id`、状态 `pending_manager` / `pending_boss` / `answered`、次数、人数、答复等）；这些也会写回会话消息的 `meta`。问题闭环接口：`GET /api/questions/mine`（本人）、`GET /api/questions/dashboard`（经理/老板）、`POST /api/questions/{id}/answer|escalate|publish`（相应角色）。

## 配置模型与账号

复制 `.env.example` 为 `.env` 后选择一种生成方式：

- 离线：`KA_LLM_PROVIDER=extractive`（默认）。
- 当前工作区的本地真实模型：`KA_LLM_PROVIDER=openai_compatible`、`KA_LLM_MODEL=qwen2.5-3b-instruct`、`KA_LLM_BASE_URL=http://127.0.0.1:8080/v1`；运行 `.\scripts\run-local-model.cmd`。`local_models/`（约 2GB）与 `.env` 不入 zip，需自备或重下。
- Ollama：`KA_LLM_PROVIDER=ollama`，默认地址 `http://127.0.0.1:11434`。
- vLLM / OpenAI 兼容：`KA_LLM_PROVIDER=openai_compatible`，把 `KA_LLM_BASE_URL` 指向形如 `http://127.0.0.1:8000/v1` 的地址。

默认哈希向量无需下载模型；本轮已升级为 v2 签名（数字单位规范化），旧索引会自动重建。生产环境建议改用 Ollama 或 OpenAI 兼容向量，并在切换后运行 `reindex --force`。

演示账号（首次启动且用户表为空时写入）：`admin / admin123`（老板）、`manager / manager123`（经理）、`employee / employee123`（员工）。正式使用前请改 `.env` 中的 `KA_DEMO_*_PASSWORD` 并仅在可信网络运行。

问题闭环阈值：`KA_FAQ_HOT_COUNT=3`（同一问题至少被问 3 次）且 `KA_FAQ_HOT_ASKERS=2`（至少 2 位不同员工）时，问题看板建议补充资料；已回复的工单可发布成 `knowledge/uploads/faq-<分类>-<哈希>.md` 并自动重建索引。发布是经理/老板的手动决定，不是自动。

## 参考

- [README](README.md)：快速开始、登录权限、配置与输入输出示例。
- [阶段学习指南](docs/LEARNING_GUIDE.md)：每一阶段的技术栈、工作流、代码地图、本轮增强与答辩问题。
- [验收报告](docs/ACCEPTANCE_REPORT.md)：实际测试、评测、浏览器与打包记录。
- [基础评测集](examples/eval/cases.jsonl)：23 道带来源与要点的回归用例。
- [换问法评测集](examples/eval/paraphrase_cases.jsonl)：18 道同义改写/口语化与拒答回归用例。
- [真实模型输出](examples/sample-output/real-model/)：本机 llama.cpp + Qwen2.5-3B-Instruct 的一次实测；可用 `scripts/real_model_smoke.py` 重跑。
