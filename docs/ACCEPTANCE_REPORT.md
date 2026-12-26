# 知源 Knowledge Ark 验收报告

- **验收日期**：2026-12-26（Asia/Shanghai）
- **交付版本**：v1.0.0（第四轮：问题分类、经理/老板升级与资料补充闭环）
- **项目位置**：`D:\Agent Personal AI Assistant`
- **运行模式**：当前工作区 `.env` 使用 **llama.cpp llama-server + Qwen2.5-3B-Instruct（Q4_K_M，CPU）**，OpenAI 兼容接口 `http://127.0.0.1:8080/v1`；离线 `extractive` 模式与哈希向量仍保留。嵌入未切换到真实模型。
- **数据库**：`data/auth.sqlite3`（用户/登录）、`data/memory.sqlite3`（会话/消息）、`data/questions.sqlite3`（提问事件/工单/FAQ 发布记录）、`data/index.json`（资料/片段/哈希向量）；验收后测试会话、工单已清空。
- **Git 状态**：**未执行** `git init`、提交、推送或上传；项目根目录没有 `.git`

第三轮重写离线聊天与拒答并接入真实本地模型；第四轮把“员工问不到→分类收集→先转经理→经理不会转老板→问得多的补进资料”做成闭环。设计与踩坑详见 [阶段学习指南](LEARNING_GUIDE.md) 第 10.8 节。

## 1. 验收结论

| 验收项 | 结果 | 证据 |
| --- | --- | --- |
| 自动测试 | 通过：**99 / 99**（第一轮 68 + 第二轮 22 + 第三轮 3 + 第四轮 6） | `python -m unittest discover -s tests -t . -v`，24.973 s，OK |
| 基础离线评测 | 通过：**23 / 23（100%）**，平均 2.30 ms | [eval_report.json](../examples/sample-output/eval_report.json) |
| 换问法评测 | 通过：**18 / 18（100%）**，平均 1.82 ms（16 有答案 + 2 拒答） | [paraphrase_report.json](../examples/sample-output/paraphrase_report.json) |
| 离线聊天语气 | 通过：短句、变体、少感叹号/追问/说教；实测“你好”→“来了。今天怎么样？” | `tests/test_conversation.py`；[chat_answer.json](../examples/sample-output/chat_answer.json) |
| 离线拒答语气 | 通过：两句短拒答，不再出现三条建议的长模板 | [refusal_answer.json](../examples/sample-output/refusal_answer.json) |
| 客服腔过滤 | 通过：识别并替换“有什么可以帮助你的吗”等短客服套话；去掉“我来给你讲个笑话”铺垫 | `tests/test_conversation.py`；[conversation.py](../knowledge_ark/conversation.py) |
| 真实模型会话 | 通过：Qwen2.5-3B-Instruct 实跑；问候/情绪/常识/建议均有真实回复，不再仅模板 | [real-model/](../examples/sample-output/real-model/) |
| 真实模型 RAG | 通过：真实生成 5 天年假、600 元住宿，带 `[1]` 并通过本地引用校验 | [real_rag.json](../examples/sample-output/real-model/real_rag.json)、[real_paraphrase.json](../examples/sample-output/real-model/real_paraphrase.json) |
| 真实模型拒答 | 通过：火星研发中心在模型判定资料不足后直接短拒答，不再空转 5 次检索 | [real_refusal.json](../examples/sample-output/real-model/real_refusal.json) |
| 真实模型工具 | 通过：计算题经模型选择计算器，回答 574 | [real_calculator.json](../examples/sample-output/real-model/real_calculator.json) |
| 示例资料入库 | 通过：12 份，53 个片段，0 个解析错误 | `/api/health`；`data/index.json` |
| 角色权限 | 通过：老板/经理可管理；员工只读看全文；401/403；会话按用户隔离 | `tests/test_auth.py`、`tests/test_web_auth.py`；E2E |
| 问题分类与收集 | 通过：9 类规则分类、稳定分组键、员工提问事件、同组未结工单合并；经理/老板提问和闲聊不建单 | `tests/test_questions.py`、`tests/test_web_questions.py`；`ui-question-board.png` |
| 经理/老板升级 | 通过：员工未答→`pending_manager`；经理可回复或转老板→`pending_boss`；老板回复后员工在「我的提问」看到答复；越权 403/409 | `tests/test_web_questions.py`；`ui-my-questions.png` |
| 高频补充资料 | 通过：默认 ≥3 次且 ≥2 人标为高频；已回复工单发布为 `uploads/faq-*.md` 并自动重建索引；同一问题之后可由 RAG 引用回答 | `tests/test_web_questions.py`；`docs/LEARNING_GUIDE.md` 10.8 |
| 真实浏览器 E2E | 通过：真实模型下的登录、权限、聊天、RAG、计算器、拒答、全文阅读、真实模型下的提问→转经理→经理回复→员工查看、390px 移动端；`pageErrors=[]` | [ui-smoke-result.json](screenshots/ui-smoke-result.json) 与 12 张截图 |
| Skill 打包 | 通过：zip 内工程完整；解压后独立索引/提问成功；模型与 `.env` 不入包 | `tests/test_skill_package.py`；`dist/knowledge-ark-skill-1.0.0.zip` |
| 文档 | 通过：README、阶段学习指南（含 10.8 问题闭环）、验收报告、SKILL、示例、12 张截图 | 根目录 `README.md`、`docs/`、`SKILL.md` |

## 2. 自动测试

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -t . -v
```

最后一次运行：

```text
Ran 99 tests in 24.973s
OK
```

| 测试文件 | 用例数 | 覆盖重点 |
| --- | ---: | --- |
| `tests/test_text.py` | 9 | 分词、问题词剥离、追问、软换行、句子切分、计算器白名单/注入拒绝 |
| `tests/test_loaders_chunking.py` | 12 | Markdown/HTML/CSV/JSON/编码/DOCX/XLSX/PPTX/PDF、坏文件、切片与重叠 |
| `tests/test_memory.py` | 5 | 会话持久化/排序/标题/级联删除、非法输入、`owner_id` 隔离、v1→v2 迁移 |
| `tests/test_knowledge.py` | 9 | 索引、增量、失配、坏文件不阻断、上传/删除路径、嵌入失败保护旧索引 |
| `tests/test_agent.py` | 15 | 抽取式响应、追问、拒答、时间/计算、LLM 引用校验、ReAct 多步、回退、最大步数、无工具 affordance 的直接拒答 |
| `tests/test_providers_tools.py` | 7 | Ollama/OpenAI 兼容生成与向量契约、鉴权、错误、联网/天气、工具注册、v2 签名 |
| `tests/test_web_api.py` | 7 | HTTP 全链路、NDJSON、校验、上传限制/路径穿越、会话、安全头（`auth_enabled=False` 兼容路径） |
| `tests/test_eval_cli.py` | 4 | 指标、CLI、JSON、多轮会话、评测落盘；eval 强制离线抽取 |
| `tests/test_query_normalize.py` | 5 | 数字单位、同义/口语、礼貌前缀、基础 + 换问法共 41 题回归 |
| `tests/test_conversation.py` | 10 | 社交意图、内部守卫、个人求助与内部问题区分、离线短句、客服腔检测/替换、笑话铺垫清理、LLM 对话、失败回退、内部未知不聊天化 |
| `tests/test_auth.py` | 4 | PBKDF2 哈希、不存明文、种子账号、角色、token 哈希/吊销、用户创建校验 |
| `tests/test_web_auth.py` | 4 | Cookie 属性、错误密码、401/403、经理/老板管理、员工只读全文、会话 404 隔离、自定义密码不泄露 |
| `tests/test_questions.py` | 4 | 9 类分类、稳定分组键、提问事件、工单合并/次数人数、经理答/升级/老板答、高频聚合、FAQ 文档与发布 |
| `tests/test_web_questions.py` | 2 | HTTP 闭环：员工→经理→老板、看板审批、403/409、发布 FAQ 后 RAG 引用、经理提问不建单、消息 meta 持久化 |
| `tests/test_skill_package.py` | 2 | SKILL/README 契约、zip 内容/排除项、解压后独立运行 |

单元/接口测试不访问真实模型服务；真实模型另外用 `scripts/real_model_smoke.py` 做小规模实测（见第 4 节）。为了让离线评测可复现，`run.cmd eval` 会强制使用 `extractive` 设置，不会因为 `.env` 接了真实模型就等待 41 次模型生成；`ask` / `serve` 才使用 `.env` 里的模型。

## 3. 离线评测

### 3.1 基础回归集

`.\scripts\run.cmd eval`；评测集 [cases.jsonl](../examples/eval/cases.jsonl)（23 条：20 有答案、3 应拒答）。

| 指标 | 数值 |
| --- | ---: |
| 通过 / 总数 | 23 / 23 |
| 综合通过率 | 100.0% |
| 检索来源命中率（Top 5） | 100.0% |
| 要点词命中率 | 100.0% |
| 引用覆盖率 | 100.0% |
| 拒答准确率 | 100.0% |
| 平均单题耗时 | 2.30 ms |

### 3.2 换问法集

`.\scripts\run.cmd eval --cases examples\eval\paraphrase_cases.jsonl --out examples\sample-output\paraphrase_report.json`；评测集 [paraphrase_cases.jsonl](../examples/eval/paraphrase_cases.jsonl)，**18 条 = 16 有答案 + 2 应拒答**。

| 指标 | 数值 |
| --- | ---: |
| 通过 / 总数 | 18 / 18 |
| 综合通过率 | 100.0% |
| 检索来源命中率（Top 5） | 100.0% |
| 要点词命中率 | 100.0% |
| 引用覆盖率 | 100.0% |
| 拒答准确率 | 100.0% |
| 平均单题耗时 | 1.82 ms |

> 说明：这两套是**演示语料上的离线回归**，换问法层是可审阅的规则 + 数字单位规范化，不是通用语义理解；不代表真实模型质量或任意企业语料准确率。

## 4. 真实本地模型实测

### 4.1 部署

- 运行时：`llama.cpp` b7589 Windows CPU 构建的 `llama-server.exe`（公开预编译包经 hf-mirror 下载），提供 OpenAI 兼容 `/v1/chat/completions`。
- 模型：`Qwen2.5-3B-Instruct-GGUF` 的 `qwen2.5-3b-instruct-q4_k_m.gguf`（约 **2.0 GB**，ModelScope 下载），CPU 8 线程、上下文 4096。
- `.env`：`KA_LLM_PROVIDER=openai_compatible`、`KA_LLM_MODEL=qwen2.5-3b-instruct`、`KA_LLM_BASE_URL=http://127.0.0.1:8080/v1`、`KA_LLM_TIMEOUT=180`。`.env` 与 `local_models/` 都被 `.gitignore` 排除，也**不在 zip 内**。
- 启动：`.\scripts\run-local-model.cmd`（PowerShell 脚本会自动寻找 `local_models/llama.cpp/llama-server.exe` 和 GGUF 模型）。
- 之前先试过 Qwen2.5-1.5B-Instruct：能回答一般常识，但“你好”易出客服腔、“讲笑话”常只有铺垫或无笑点、旧 RAG 提示也不带 `[1]`，所以升级并删除了 1.5B 权重；这不是“只配置没运行”。

### 4.2 实测输出（`scripts/real_model_smoke.py`，一次真实运行）

| 问题 | answer_mode / route | 回答（节选） | 耗时 |
| --- | --- | --- | ---: |
| 你好！ | `llm_chat` / `chat` | 嗨！咋样？ | 0.59 s |
| 今天有点累 | `llm_chat` / `chat` | 歇会儿，别急着做事。 | 1.27 s |
| 李白是谁？ | `llm_chat` / `chat` | 李白是唐朝的诗人，写了很多有名的诗。 | 1.45 s |
| 老板让我周末加班，我该怎么拒绝？ | `llm_chat` / `chat` | 可以委婉地说：“最近手头的工作挺多的，周末还是先调整一下，等下周再加班吧。” | 3.10 s |
| 员工入职满一年后，每年有几天年假？ | `llm_rag` / `rag` | 入职满一年后，每年有 5 天年假 [1]。 | 2.11 s |
| 在北京出差住酒店，一晚最多能报多少钱？ | `llm_rag` / `rag` | 北京出差住酒店，一晚最多能报 600 元 [1]。 | 2.25 s |
| 公司是否在火星设有研发中心？ | `insufficient` / `insufficient` | 手头的资料里没找到相关内容，我就不乱猜了。…… | 0.47 s |
| 请计算 (1280 * 0.85 + 60) / 2 等于多少？ | `llm_agent` / `agent` | 计算结果是 574 | 11.0 s |

原始 JSON 与模型信息在 [real-model/](../examples/sample-output/real-model/)（`model_info.json`、`real_*.json`）。模型有随机性，重跑措辞和耗时可能不同；这只是一次实测，不是 benchmark。3B 对复杂职场建议的回答只算中规中矩，不能夸大为大模型级体验。

### 4.3 语气改动与真实模型配合

- **离线聊天**：`offline_chat_reply()` 改成 1–3 句短回复，按问候时间/情绪类型/用餐时段稳定选择变体；不再“每句感叹号、每次追问、动辄长篇共情”。例：“你好！”→“来了。今天怎么样？”；“今天有点累”→“听着就挺累的。先把手头的事放一放，缓口气再说。”；“讲个笑话”→只讲一条本地短笑话。
- **拒答**：`INSUFFICIENT_ANSWER` 从带 1/2/3 建议的长文本缩为“手头的资料里没找到相关内容，我就不乱猜了。你可以换个更具体的说法，或者把相关文件补进来再问我。”
- **客服腔过滤**：`has_service_voice()` 识别短回复中的“有什么可以帮助你的吗”“很高兴为您服务”“希望对你有所帮助”“作为一个 AI 助手”等；一旦命中就用离线自然短句替代。`polish_chat_reply()` 去掉“知源：”“好的，我来给你讲个笑话。”等助手式铺垫。
- **LLM Prompt**：通用对话改成“在微信上回复同事”，禁止客服套话、感叹号、列点和每次都反问，并给出风格示例；RAG Prompt 加严格的 `[1]` 示例。真实 3B 在加示例后 RAG 通过本地引用校验。
- **路由**：一般常识问题（如“李白是谁”）在有模型时直接走 `chat`，不再先强行进入公司引用校验；个人求助如“老板让我周末加班，我该怎么拒绝？”不再因“老板/加班”被一味当制度查询；真正问公司规定仍走 RAG/拒答。
- **不空转**：真实 3B 在“火星研发中心”上曾连续执行 5 次本地检索、耗时约 95 秒才结束；现在 grounded 模型判 `INSUFFICIENT` 且问题不需要计算/时间/联网时直接短拒答（0.5 秒左右）；需要计算器的题仍进入 ReAct 工具。
- **小模型不擅长的固定请求**：本机 1.5B/3B 的现场“讲笑话”输出都不稳定（常只有铺垫或无包袱），“讲个笑话”改由本地短笑话库直接回应；这是诚实的取舍，不宣称“所有闲聊都由模型生成”。

## 5. CLI 样例（离线 + 真实模型）

- 离线样本用 `KA_LLM_PROVIDER=extractive` 重跑：`examples/sample-output/ask_answer.json`、`tool_answer.json`、`refusal_answer.json`、`chat_answer.json`、`chat_general_offline.json`、`paraphrase_answer.json`、`search_result.json`、两份评测报告。拒答样本已更新为新的两句短拒答；聊天样本已更新为“来了。今天怎么样？”。
- 真实模型样本：`examples/sample-output/real-model/real_*.json` 与 `model_info.json`，由 `scripts/real_model_smoke.py` 真实调用写入，不经手工改写。
- README 的示例输出已对齐这两类真实运行结果，并明确标注哪些是离线、哪些是真实 3B。

## 6. Web API、权限与浏览器 E2E

### 6.1 自动测试（保留上轮并补本轮）

- 旧 `tests/test_web_api.py` 覆盖静态/安全头/路径穿越/健康检查/会话/NDJSON/上传/删除/重建/超限；`auth_enabled=False` 只是兼容测试路径，网页默认仍启用登录。
- `tests/test_auth.py` + `tests/test_web_auth.py` 覆盖：未登录 401、错误密码、HttpOnly Cookie、退出后失效、经理/老板 `manage_documents=True`、员工 False、员工上传/删除/重建 403、员工可读资料全文、跨用户会话 404、自定义演示密码不泄露。
- `tests/test_conversation.py` 覆盖语气/路由：离线短句、客服腔检测与替换、“讲笑话”不被空铺垫糊弄、个人吐槽/拒绝加班与公司制度问题的区分、LLM 对话以及 ProviderError 回退。
- `tests/test_questions.py` 覆盖：9 类分类、稳定分组键、工单创建/合并/次数与人数、高频阈值、经理回复、转老板、老板回复、FAQ 文档内容、发布状态与权限。
- `tests/test_web_questions.py` 覆盖 HTTP 闭环：员工首问→第二员工同问→第三问成为高频→经理看板→未回复发布会 409→回复→员工「我的提问」→发布 FAQ→资料数增加→同问走 RAG 引用“导盲犬”答复；以及经理升级→经理不能再答→老板答；同时验证员工看板 403、经理自己的提问不建单、工单附加信息写入持久化消息 meta。

### 6.2 真实浏览器 E2E（真实模型）

无头 Microsoft Edge（159.0.4402.78）+ DevTools Protocol，脚本 [ui_smoke.mjs](../scripts/ui_smoke.mjs)；服务运行真实 Qwen2.5-3B，原始结果见 [ui-smoke-result.json](screenshots/ui-smoke-result.json)。

- 登录页 3 个演示账号，`#app` 初始隐藏；经理登录后 `管理资料` 可用、`重新索引` 可见；员工登录后只看到 `查看资料`，上传/重建/删除均隐藏，只读提示可见；员工直接 `fetch('/api/reindex')` 返回 **403**。
- 经理在真实模型下：年假题得到 `生成式 RAG · 已校验引用`，答案含 5 天、1 个引用按钮，证据面板有 1 张被引用卡 + 4 个其他召回；点击 `cite-ref` 对应卡 `flash` 高亮；耗时约 1.70 s。
- 经理真实聊天：“你好！”→“嗨！咋样？”；助手模式 `通用对话 · 自然交流`，trace 含“识别为日常对话”，证据面板为“这是一次日常对话”；无引用是正常现象。
- 经理真实换问法：“在北京出差住酒店，一晚最多能报多少钱？”→含“600 元”，通过引用校验。
- 经理计算题：模型选择安全计算器，回答含 574，trace 有“工具 · 安全计算器”，状态“已调用工具”。
- “公司是否在火星设有研发中心？”：显示“证据不足 · 已拒答”，回答为新短拒答，trace 无“日常对话”。
- 经理/员工都能打开“员工假期与考勤制度”全文（6 个片段）；经理资料库 12 行、12 个删除按钮；员工 12 行、0 个删除按钮。
- 员工在真实模型下问“公司允许带宠物上班吗？”：回答为短拒答，消息下方出现“行政与办公 · 资料里没找到，已转给经理。回复会出现在左侧「我的提问」里。”；打开「我的提问」看到工单为 `已转给经理`。
- 经理登录后打开「问题看板」：看到该工单、分类“行政与办公”、次数/人数、回复输入框和“转给老板”按钮；填写“目前不允许带宠物上班，导盲犬等工作犬按行政流程单独申请。”并点击“回复员工”，工单转入“最近回复”。员工重新登录后打开「我的提问」，看到状态“已回复”和完整答复、答复人“李经理（经理）”。
- 390×844 移动端 `scrollWidth=390`、侧栏隐藏、Inspector 关闭；全流程 `pageErrors=[]`，12 张截图已用真实模型重拍。

### 6.3 截图

![登录页](screenshots/ui-login.png)

![经理首页（真实本地模型）](screenshots/ui-home.png)

![真实模型 RAG 回答与证据](screenshots/ui-answer.png)

![真实模型日常对话](screenshots/ui-chat.png)

![真实模型计算器轨迹](screenshots/ui-tool.png)

![经理资料管理](screenshots/ui-library.png)

![资料全文阅读](screenshots/ui-document.png)

![员工只读资料库](screenshots/ui-employee-library.png)

![员工阅读全文](screenshots/ui-employee-document.png)

![问题看板](screenshots/ui-question-board.png)

![我的提问与经理回复](screenshots/ui-my-questions.png)

![390px 移动端](screenshots/ui-mobile.png)

## 7. Skill 打包与独立运行

命令：`.\.venv\Scripts\python.exe scripts\package_skill.py`

- 归档：`dist/knowledge-ark-skill-1.0.0.zip`；校验值同目录 `.sha256`（最终哈希在重新打包后更新）。
- zip 顶层 `enterprise-knowledge-agent/`；包含 `SKILL.md`、`README.md`、`LICENSE`、`pyproject.toml`、`.env.example`、`knowledge/`（仅 12 份演示语料；不含用户上传/FAQ）、`knowledge_ark/`（含 `questions.py`）、`examples/`（含真实模型样例）、`scripts/`（含 `run-local-model.*`、`real_model_smoke.py` 和 `start-all.*`）、`tests/`（含问题闭环测试）、`docs/`（含 12 张新截图）。
- 明确排除 `data/`、`auth.sqlite3`、`memory.sqlite3`、`questions.sqlite3`、`knowledge/uploads/`（用户上传和发布的 FAQ）、`.env`、`.venv/`、`.tmp/`、`.git/`、`dist/`、`__pycache__/`；**`local_models/`（约 2 GB 的 llama.cpp 与 Qwen 权重）不入包**，`.gitignore` 也排除了它。
- `tests/test_skill_package.py` 解压后在独立临时目录执行 `reindex --force`（12 份 / 53 片段）与 `ask --json`（5 天年假）均通过。

## 8. 未验证项与边界

1. **Ollama / vLLM / 更大模型**：已实测的是 llama.cpp + Qwen2.5-3B-Instruct（CPU）；没有真实跑 Ollama、vLLM、7B+ 或云端 API。Ollama/OpenAI 兼容协议仍由本地桩测试覆盖。
2. **真实模型质量**：3B 的复杂建议、开放话题深度仍有限；样本是少数真实运行，不是大规模人工评分或 benchmark。温度 0.1 且未固定随机种子，输出/耗时可能变化。
3. **真实 embedding**：向量仍是离线哈希特征；未切换真实 embedding/FAISS/Chroma。RAG 质量提升来自真实生成 + 本地检索，不是向量语义升级。
4. **规则换问法**：同义词/口语/数字规范化只覆盖预设典型表达；任意改写仍可能失败。18/18 换问法评测是离线回归，不代表真实模型对所有改写的表现。
5. **模型文件分发**：zip 不含模型权重、运行时或 `.env`；别人需要自备 `local_models/` 或接入 Ollama/OpenAI 兼容服务。`scripts/run-local-model.cmd` 默认寻找本机 `local_models/llama.cpp` 与 `local_models/*q4_k_m.gguf`。
6. **资源与延迟**：CPU 3B 在本机约 0.5–3 秒回复常见聊天/RAG，个别计算题约 11 秒；更大的上下文/并发未压测。模型文件约 2.0 GB，验收时 `llama-server` 工作集约 3.2 GB，建议至少留 4 GB 可用内存。
7. **账号安全边界**：本地演示账号体系（PBKDF2、HttpOnly Cookie、401/403、会话隔离）已实现，但没有用户管理界面、改密/找回、限速/锁定、CSRF token、审计日志、多租户或文档级 ACL；不要直接将默认演示账号公网暴露。
8. **其他未测**：扫描 PDF/OCR、任意 Python 执行、真实联网搜索/天气（默认关闭，仅桩测试）、压力/并发大数据测试。
9. **Git/上传**：未执行任何 Git 初始化、提交、推送或上传。
10. **问题闭环的边界**：只收集员工的网页提问；经理/老板自己的提问不建单。没有站内红点、邮件或即时通讯推送，员工要打开「我的提问」看进展、经理要打开「问题看板」看新问题；没有 SLA、超时提醒、优先级或负责人自动分派。高频分组使用字面规范化键，不是语义聚类（“年假怎么算”和“年假能休几天”可能分组不同）；分类也是规则而非自动学习。FAQ 发布由经理/老板手动点击，不自动发布；删除已发布的 FAQ 资料目前只删除文档与重建索引，工单上的 `published_source`/`faq_publications` 记录不会自动回滚（看板可能仍显示“已补充资料”），后续应补撤回/版本流程。
11. **工单质量**：本轮用 API 自动化测试覆盖“升级给老板→老板回答”，浏览器 E2E 覆盖“员工转经理→经理回复→员工查看”；没有用真实浏览器单独点过“我也答不了，转给老板”后的老板端界面动作。高频阈值默认 3 次 / 2 人只用于建议，不代表统计显著或业务上一定该发布。

## 9. 复现步骤

```powershell
# 1) 索引与自检（当前工作区 .env 指向本地真实模型）
.\scripts\run.cmd reindex --force
.\scripts\run.cmd doctor

# 2) 启动真实本地模型（终端 1；当前工作区已下载约 2GB 的运行时与权重）
.\scripts\run-local-model.cmd

# 3) 真实模型实测（另一终端；约几十秒，可能因 CPU/随机性更久）
.\.venv\Scripts\python.exe scripts\real_model_smoke.py

# 4) 单题体验（模型在线时走 llm_rag/llm_chat；没有模型服务时会带 warnings 回退）
.\scripts\run.cmd ask "员工入职满一年后，每年有几天年假？"
.\scripts\run.cmd ask "你好！"

# 5) 离线评测（eval 会强制 extractive，不受 .env 真实模型影响）
.\scripts\run.cmd eval
.\scripts\run.cmd eval --cases examples\eval\paraphrase_cases.jsonl --out examples\sample-output\paraphrase_report.json

# 6) 全部测试（约 26 秒，99 项；不访问真实模型服务）
.\.venv\Scripts\python.exe -m unittest discover -s tests -t . -v

# 7) 启动网页（模型在线时走真实模型；模型未启动则回退离线）
.\scripts\run.cmd serve
# 登录页点击演示账号：admin/admin123（老板）、manager/manager123（经理）、employee/employee123（员工）

# 8) 问题闭环：员工问“公司允许带宠物上班吗？”→ 消息下方“已转给经理”；
#    员工侧栏「我的提问」看进展；经理「问题看板」回复（或转给老板）；
#    同问 ≥3 次且 ≥2 位同事时出现“高频问题”，已回复的可“补充到资料库”；
#    员工再问相同问题，会检索到新 FAQ 并带引用回答。

# 9) 重新生成 Skill zip（可选；不含 .env、questions.sqlite3 与 local_models）
.\.venv\Scripts\python.exe scripts\package_skill.py
```

> 本报告数据来自本机实际运行；真实模型输出由 Qwen2.5-3B-Instruct 生成并写入 `examples/sample-output/real-model/`，没有手工加工。离线评测/单元测试继续使用确定性路径，二者在文档中明确分开。
