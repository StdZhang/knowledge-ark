# 从图片设想到本地成品：知源 Knowledge Ark 阶段学习指南

> 这份文档写给“先把项目跑通，再逐步吃透”的读者。它不是 API 手册，而是把本项目从需求、设计、编码、踩坑到验收的每一阶段，连同技术栈和工作流一起记下来，方便你之后复习、向老师解释，或继续改造成更完整的毕设。
>
> 对应版本：**知源 Knowledge Ark v1.0.0** · 记录日期：2026-12-26 · 全部开发均在本地完成，未初始化 Git，未上传 Git 仓库或 GitHub。

## 0. 先看结论

本项目已经是一个**能运行、能上传资料、能回答、能引用、能拒答、能评测、能打包**的完整本地参考版：

- 12 份虚构企业资料（8 份 Markdown，以及 DOCX / XLSX / PPTX / PDF 各 1 份），共 **53 个片段**。
- 默认离线模式不调用大模型：多格式解析 → 标题感知切片 → 查询规范化 → BM25 + 向量混合检索 → 带引用抽取式回答；内部问题证据不足则拒答，日常对话走独立的自然回应路径。
- 配置 Ollama 或 OpenAI 兼容服务后，同一套流程切换为生成式 RAG + 有界 ReAct 工具循环；模型回答要通过本地引用编号校验，失败会自动回退并留下 `warnings`。
- 内置工具：本地知识库检索、文档阅读、当前时间、安全算术计算器；可选启用 SearXNG 兼容联网检索与天气查询。
- 本地 HTTP API + 流式 WebUI：本地登录与角色权限、会话记忆（按用户隔离）、资料全文阅读、引用面板、执行轨迹、资料上传/删除、重建索引、响应式移动端布局。
- 可复现验收：**99 项标准库单元/接口测试全部通过**；基础评测 **23 / 23**、换问法评测 **18 / 18** 均通过，检索命中、要点命中、引用覆盖、拒答准确四个维度均为 100%；真实浏览器（无头 Edge）跑通了登录、经理/员工权限、自然聊天、换问法、带引用回答、工具调用、拒答、资料阅读、员工提问→经理回复→我的提问、问题看板与 390px 移动端检查。另已在本机用 **llama.cpp + Qwen2.5-3B-Instruct（Q4_K_M）** 真实跑通对话、RAG、拒答与计算工具，原始输出见 `examples/sample-output/real-model/`。

完整测试与评测证据见 [验收报告](ACCEPTANCE_REPORT.md)，示例输出见 `examples/sample-output/`，界面截图见 `screenshots/`。

---

## 1. 需求分析：图片里有什么，最后交付了什么

### 1.1 图片原文要点

图片描述的是一个“企业知识库 Agent”毕设设想：

1. **背景**：内部管理制度、产品手册、项目资料多、散、查起来慢；通用大模型不能直接访问私有数据，回答容易缺少业务依据。
2. **总体思路**：Agent + RAG；使用 FAISS + BM25 混合检索；信息不足时由 ReAct Agent 自主使用联网搜索、文档阅读、Python 工具；降低幻觉，支持多步复杂任务。
3. **技术亮点**：
   - Ollama / vLLM 多方案本地或云端模型部署，支持 Qwen 等开源模型；
   - LangChain 生态：Prompt、Function Calling、长期记忆、RAG；
   - FAISS / Chroma / Milvus / Pinecone 向量数据库，多格式切片、量化、相似度检索、知识管理；
   - FastAPI 后端 + Gradio 前端分离，流式对话 WebUI，可交互多模态；
   - 内置 Agent 工具集：时间、联网检索、代码执行、天气、自定义工具、反馈闭环。

### 1.2 本项目对“Skill”的理解

本项目把“Skill”落实为两件同时存在的东西：

- 一个符合 Agent Skills 常见约定的入口文件 [SKILL.md](../SKILL.md)：有 YAML 前置元数据（`name`、`description`），说明何时使用、工作流、输出约定和边界。
- 一个真正可运行的工程包 [knowledge_ark](../knowledge_ark)：Skill 不是一段提示词，而是可以被命令行、HTTP API 和网页调用，并带测试与示例的完整实现。

### 1.3 本次交付范围

| 维度 | 本次已经落地 | 本次没有假装已经落地 |
| --- | --- | --- |
| 知识入库 | Markdown、TXT、CSV/TSV、JSON、HTML、DOCX、XLSX、PPTX；PDF 通过可选 `pypdf` | 扫描件 OCR、旧版 DOC/XLS/PPT、图片/视频解析 |
| 检索 | 标题感知切片、字符重叠、BM25、哈希向量、RRF、证据覆盖判定 | FAISS/Chroma/Milvus/Pinecone、ANN、量化、重排模型 |
| 回答与对话 | 离线抽取式 RAG；Ollama / OpenAI 兼容生成式 RAG；本地引用校验；日常对话路线（离线模板 / 通用模型）；内部问题拒答与通用话题兜底的边界 | 真实大模型的端到端质量实验；离线模式不是开放域大模型 |
| Agent | 有界 ReAct JSON 工具循环；4 个默认工具；联网/天气可选启用；决策摘要与轨迹 | 任意 Python 代码执行（出于安全未开放）、多 Agent 协作、人工审批流 |
| 框架 | 标准库显式实现 Prompt、工具注册、循环、记忆，概念与 LangChain/LangGraph 对应 | 并未安装或声称使用 LangChain |
| 服务 | 本地 HTTP API + 无依赖 WebUI + NDJSON 流式输出 | FastAPI + Gradio（升级路线） |
| 账号权限 | 本地登录（老板 / 经理 / 员工）；PBKDF2 密码哈希、HttpOnly 会话、服务端 401/403；员工只读查看资料全文；会话按用户隔离 | 用户管理后台、改密/找回密码、限速、多租户、文档级 ACL |
| 工程化 | 99 项测试、41 题评测（23 基础 + 18 换问法）、真实浏览器 E2E、真实本地模型实测、问题闭环与 12 张截图 | Git 提交、推送、CI、Docker、公网部署 |

> 为什么这么选？这次环境无法正常访问包源（PyPI/镜像的 TLS 连接失败），也没有已安装的 FAISS、LangChain、FastAPI、Gradio、Ollama。与其写一个装不上的“大而全”，不如先做一个**零强制依赖、可离线复现**的版本，把每个核心概念显式实现出来，再在升级路线里替换为图片中的技术栈。这样你之后学 LangChain、FAISS、FastAPI 时，能清楚知道每个框架到底替你做了什么。

### 1.4 验收标准

1. 能在 Windows 本机用 `.\scripts\run.cmd reindex` 建立索引并运行。
2. 普通问题给出带来源引用的回答；无关问题不能硬答。
3. 能上传或移除资料并重新索引；多格式样例能入库。
4. 工具问题进入工具路径，结果可核对，工具失败不会编造。
5. 追问能利用上一轮问题；重开网页仍能读取本地会话。
6. 测试、评测可重复执行；打包后的 zip 解压后能独立 reindex 与提问。
7. 文档记录每阶段技术栈、工作流、关键代码、验收方式和升级方向。

---

## 2. 技术全景与架构

### 2.1 实际技术栈

| 层 | 使用的技术 | 说明 |
| --- | --- | --- |
| 语言 | Python 3.10+（本地验证 3.12.14） | 核心只用标准库；类型注解提高可读性 |
| 文本格式 | Markdown / HTML / CSV / JSON | 标准库 `re`、`html.parser`、`csv`、`json` |
| Office | DOCX / XLSX / PPTX | `zipfile` + `xml.etree.ElementTree` 直接解析 OOXML |
| PDF | `pypdf`（可选） | 需要时 `pip install -r requirements-optional.txt`；未安装时给出明确错误 |
| 检索 | 自实现 BM25 + 哈希向量 + RRF | 中文按字符二元组（bigram）；英文按单词并去停用词 |
| 查询规范化 | 可审阅的正则/同义短语表、中文数字单位归一 | `query_normalize.py`；离线改善换问法，不是通用语义理解 |
| 向量 | 默认 384 维特征哈希；可换 Ollama / OpenAI 兼容嵌入 | 离线哈希不是语义模型；用于先跑通接口与全流程 |
| 模型 | `extractive` / `ollama` / `openai_compatible` | HTTP 适配器；支持 vLLM 的 OpenAI 兼容接口 |
| 日常对话 | 意图路由、短句模板、客服腔过滤、内部问题关键词守卫、LLM 通用 Prompt | 离线常见闲聊；开放话题由真实模型完成（本机 3B 已实测） |
| 记忆 | SQLite（`sqlite3`） | `data/memory.sqlite3`，`sessions` 带 `owner_id`，读取/删除按用户隔离 |
| 账号与权限 | SQLite 用户/登录会话、PBKDF2-HMAC-SHA256、HttpOnly Cookie | `data/auth.sqlite3`；老板/经理可管理资料，员工只读；服务端 401/403 |
| 持久化 | JSON 索引（`data/index.json`） | 文档、片段、向量、配置签名、错误列表 |
| 服务 | `http.server.ThreadingHTTPServer` | 标准库本地 HTTP；默认 `127.0.0.1:8765` |
| 流式 | NDJSON（每行一个 JSON 事件） | `stage` / `token` / `result` / `error` |
| 前端 | 原生 HTML + CSS + ES2020 JavaScript | 单页无外部依赖；没有 React/Vue/构建步骤 |
| 浏览器验收 | Node 24 + 无头 Edge DevTools Protocol | 可选脚本 `scripts/ui_smoke.mjs`；非运行必需 |
| 测试 | `unittest` | 标准库；`python -m unittest discover -s tests -t .` |
| 启动器 | `scripts/run.cmd`、`run.ps1`、`run.sh` | PowerShell 执行策略不允许直接跑 `.ps1`，所以主入口是 `.cmd` |
| 打包 | Python `zipfile` | `scripts/package_skill.py`；不使用 Git/网络 |

### 2.2 数据流图

```mermaid
flowchart LR
    D[knowledge 文档] --> L[loaders 多格式解析]
    L --> C[chunker 标题感知切片]
    C --> E[embedder 哈希/外部向量]
    C --> I[(data/index.json)]
    E --> I
    I --> R[HybridRetriever]
    R --> B[BM25 排序]
    R --> V[向量余弦排序]
    B --> F[RRF 融合]
    V --> F
    F --> A[KnowledgeAgent]
    U[CLI / WebUI / HTTP] --> A
    A --> M[(SQLite 会话记忆)]
    A --> P[生成模型 provider 可选]
    A --> T[ToolRegistry]
    T --> T1[local_search / read_document]
    T --> T2[current_time / calculator]
    T --> T3[web_search / weather 可选]
    T --> O[工具观察 Observation]
    O --> A
    A --> S[回答 + citations + evidence + trace + warnings]
```

### 2.3 模块地图

| 文件 | 你会在里面学到什么 | 关键符号 |
| --- | --- | --- |
| [config.py](../knowledge_ark/config.py) | 配置对象、环境变量优先级、`.env` 读取、默认值即文档 | `Settings`、`Settings.from_env` |
| [text.py](../knowledge_ark/text.py) | 规范化、中文 bigram 分词、问题词剥离、软换行合并、追问判断 | `tokenize`、`strip_question_filler`、`split_sentences`、`rewrite_followup` |
| [query_normalize.py](../knowledge_ark/query_normalize.py) | 同义短语、口语问法、中文数字单位；“一年 ↔ 1 年”“口令 ↔ 密码”等 | `normalize_query`、`normalize_numeric_units` |
| [conversation.py](../knowledge_ark/conversation.py) | 日常对话意图、内部问题守卫、离线回应、通用对话 Prompt | `detect_chat_intent`、`is_general_conversation`、`offline_chat_reply` |
| [loaders.py](../knowledge_ark/loaders.py) | 不安装 Office 库也能读 OOXML；PDF 可选；上传文件名清洗 | `parse_bytes`、`parse_file`、`sanitize_upload_name` 在 knowledge.py |
| [chunking.py](../knowledge_ark/chunking.py) | 标题栈、章节路径、自然边界、重叠窗口、稳定 ID | `split_sections`、`chunk_document` |
| [providers.py](../knowledge_ark/providers.py) | HTTP 模型适配器的请求/响应/报错；特征哈希向量 | `OllamaLLM`、`OpenAICompatibleLLM`、`HashingEmbedder`、`build_llm` |
| [retrieval.py](../knowledge_ark/retrieval.py) | BM25 公式、向量归一化点积、RRF、证据覆盖判定 | `BM25Index`、`VectorIndex`、`HybridRetriever`、`assess_evidence` |
| [knowledge.py](../knowledge_ark/knowledge.py) | 索引构建与增量判断、原子写盘、上传/删除路径保护、并发锁 | `KnowledgeBase.reindex`、`add_bytes`、`delete_document`、`stats` |
| [agent.py](../knowledge_ark/agent.py) | RAG 优先、日常对话分流、抽取式回答、LLM 引用校验、ReAct 循环、回退、轨迹 | `KnowledgeAgent.answer`、`compose_extractive_answer`、`detect_direct_intent` |
| [tools.py](../knowledge_ark/tools.py) | 工具注册表、JSON Schema、AST 白名单计算器、网络工具 | `ToolRegistry`、`safe_calculate`、`build_tool_registry` |
| [memory.py](../knowledge_ark/memory.py) | SQLite 表结构、会话归属、历史窗口、级联删除 | `MemoryStore`、`session_owner`、`SessionAccessError` |
| [auth.py](../knowledge_ark/auth.py) | 本地用户、PBKDF2 密码哈希、随机会话 token、老板/经理/员工角色 | `AuthStore`、`can_manage_documents`、`hash_password` |
| [evaluation.py](../knowledge_ark/evaluation.py) | 带来源/要点/拒答的评测指标 | `load_cases`、`evaluate` |
| [cli.py](../knowledge_ark/cli.py) | 子命令、退出码、人类可读输出与 `--json` | `build_parser`、`main` |
| [web/server.py](../knowledge_ark/web/server.py) | 路由、上传限额、路径穿越防护、NDJSON 流、CSP | `Application`、`ArkRequestHandler`、`create_server`、`serve` |
| [web/static/app.js](../knowledge_ark/web/static/app.js) | 无框架 SPA 的状态、渲染、SSE 式读取、弹层、响应式交互 | `sendQuestion`、`renderInspector`、`renderDocsModal`、`handleFiles` |
| [web/static/app.css](../knowledge_ark/web/static/app.css) | 界面布局、视觉层次、响应式与动画 | 设计令牌、三栏布局、媒体查询 |

---

## 3. 分阶段工作流

### 阶段 0：需求冻结与环境确认

**目标**：把图片里的“愿景”改成这次可以验收的“交付物”。

**工作流**

1. 逐条抄下图片中的项目背景、核心亮点，区分“必须有”“可替代”“留作升级”。
2. 确认工作区为空，确定根目录放 README、SKILL、代码、语料、测试、文档。
3. 检查本机运行环境：Windows、Python 3.12.14（虚拟环境）、Python 3.13.5、Node 24、Edge/Chrome 可用。
4. 探测包源和模型服务：PyPI/镜像无法稳定访问，也无已安装的 FAISS、LangChain、FastAPI、Gradio、Ollama。
5. **决定**：默认路径零强制第三方依赖；真实模型和外部向量只做可选适配器；所有未安装的技术写入升级路线，不在 README 中声称完成。

**产出**：这套取舍直接体现在 `.env.example`、`requirements-optional.txt`（只有 PDF 的 `pypdf`）和 README 的“与图片设想的对应关系”表里。

**给以后提问的线索**

- “为什么不用 LangChain？”——先问框架解决什么问题，再看本项目的 `providers.py` / `tools.py` / `agent.py` 如何显式实现同样的抽象。
- “零依赖是不是意味着功能缩水？”——核心链路都保留：入库、混合检索、引用、拒答、工具循环、记忆、流式 UI；缩掉的是现成框架和向量数据库，而不是概念。

---

### 阶段 1：配置与命令行骨架

**目标**：先把“怎么配置、怎么启动、怎么退出”稳定下来。

**技术栈**：`dataclasses`、`os.environ`、`argparse`、`pathlib`。

**工作流**

1. `Settings` 用不可变 dataclass 描述所有可调参数；`from_env()` 读取 `KA_*` 环境变量。
2. `.env` 只做简单 `KEY=VALUE` 读取，**不覆盖**真实环境变量；缺少 `.env` 不报错。
3. 设计 CLI 子命令：`reindex`、`add`、`ask`、`search`、`documents`、`serve`、`eval`、`doctor`。
4. 所有命令统一异常处理；`--json` 输出机器可读结果，默认输出人类可读结果。
5. 写启动脚本：`run.cmd` 是 Windows 主入口，它用**进程内** `-ExecutionPolicy Bypass` 调 `run.ps1`，不修改系统执行策略；`run.sh` 面向 Linux/macOS。
6. 注意 Windows PowerShell 5.1 会把没有 BOM 的 UTF-8 脚本误按 ANSI 读取，因此 `run.ps1` 保持**纯 ASCII**，中文由 Python 输出。

**代码入口**：`Settings` → `KnowledgeBase` → 各子命令。

**验收**

```powershell
.\scripts\run.cmd doctor
.\scripts\run.cmd doctor --json
.\scripts\run.cmd --version
```

`doctor` 会打印 Python 版本、数据/资料目录、生成模式、是否可用 `pypdf`、已启用工具以及索引状态。

**易错点**

- 目录路径一律从“运行命令时的当前目录”解析；启动器会先 `Push-Location` 到项目根目录。
- `run.cmd` 把 `%*` 原样交给 PowerShell；中文问题和 `--json` 实测可用。

---

### 阶段 2：多格式资料解析与切片

**目标**：把知识目录里的不同格式统一成带结构信息的纯文本，再切成可引用的小片段。

**技术栈**：`pathlib`、`zipfile`、`xml.etree.ElementTree`、`html.parser`、`csv`、`json`、可选 `pypdf`。

**工作流**

1. 后缀路由到对应 loader；不支持的扩展明确报错。
2. TXT/Markdown/RST 用 UTF-8（带 BOM 兼容）或 GB18030 解码；HTML 用 `HTMLParser` 跳过 `script/style`，保留标题和列表标记；CSV/TSV 每行变成 `单元格 | 单元格`；JSON 美化输出。
3. DOCX：读取 `word/document.xml`，按段落样式名 `Heading N` / `标题 N` 加 Markdown `#`，表格行变成 `单元格 | 单元格`。
4. XLSX：读取共享字符串、工作簿关系、各工作表 XML；每张表前加 `## 工作表：表名`，每行变成 `单元格 | 单元格`。不计算公式，只取文件中已保存的值。
5. PPTX：按 `ppt/slides/slideN.xml` 数字排序，每页前加 `## 第 N 页`，按段落取 `<a:t>` 文本。
6. PDF：`pypdf` 逐页提取文本，每页前加 `## 第 N 页`；若没有文本（扫描件）就明确报错，不做假 OCR。
7. 设置文件大小、zip 成员数、解压总大小上限，防止压缩炸弹类的异常输入。
8. 标题感知切片：先按 Markdown 标题维护“标题栈”，得到 `员工假期与考勤制度 > 年假` 这样的章节路径；再在每个章节内按段落、换行、句号等自然边界切到 `chunk_size=480`，相邻块保留 `chunk_overlap=72` 字符重叠，并避开把新块起点放在句中。
9. 每个块得到稳定 ID（SHA-1 截断）、文档 ID、序号、字符起点/终点。

**关键数据结构**

```json
{
  "id": "chk_……",
  "doc_id": "doc_……",
  "ordinal": 2,
  "text": "……",
  "heading": "员工假期与考勤制度 > 年假",
  "char_start": 120,
  "char_end": 580
}
```

**代码地图**：`loaders.parse_bytes` → `loaders.parse_file`；`chunking.chunk_document`；`text.split_sentences`（其中会把 PDF 软换行合并，否则一句话会被断成多行，抽取式回答就选不完整）。

**验收**：`tests/test_loaders_chunking.py` 对每种格式、编码错误、坏 zip、标题切片、长度上限、重叠、稳定 ID 都有断言；演示语料 12 份资料共 53 个片段。

**易错点**

- “标题感知”不是按固定字数硬切：同一节内的政策句子要尽量保持完整。
- `KnowledgeBase.reindex` 对单个坏文件会记录到 `errors` 并继续处理其他文件；但向量服务挂了会抛异常，旧索引不会被破坏。
- 文件指纹是**全文件 SHA-256**；重名上传不同内容会生成 `name-2.ext`，相同内容重传不重复占位。

---

### 阶段 3：索引、BM25、向量与混合检索

**目标**：让“年假有几天”这样的自然问题能找到最相关的片段，并能持久化、复用、判断是否需要重建。

**技术栈**：标准库数学与哈希、`hashlib.blake2b`、JSON 原子写盘、`threading.RLock`。

**工作流**

1. **查询规范化 + 分词**：问题先经 `normalize_query()` 做同义短语、口语规则和中文数字单位归一（例如“住酒店一晚最多能报多少钱” → “住宿每晚报销上限”，“一年” → “1年”），再剥离“请问/是多少/如何/哪些/吗”等疑问套话，得到 `focus`；文档分词也做数字单位归一，保证“一年”与“1 年”在词片上对齐。因为分词输入变了，哈希向量签名从 `v1` 升为 `v2`，旧索引在加载时会被判定为过期并自动重建，避免查询向量与文档向量口径不一致。英文按单词并去掉常见停用词；连续中文按重叠二元组切分，例如“员工年假” → `员工 / 工年 / 年假`，单字则保留单字。
2. **BM25**：对每个片段（标题 + 章节 + 正文）建立词频、长度、IDF 和倒排表。公式：

   ```text
   score(q,d) = Σ_{t∈q} IDF(t) · tf(t,d)(k1+1) / (tf(t,d) + k1(1-b+b·|d|/avgdl))
   IDF(t) = ln(1 + (N - df(t) + 0.5)/(df(t) + 0.5))
   ```

   默认 `k1=1.5`、`b=0.75`；本项目不额外安装 `rank_bm25`，公式与实现全部可读。
3. **离线向量**：`HashingEmbedder(384)` 对词片计数，以 `blake2b` 映射到 0–383 维并带正负号，权重 `1+ln(tf)`，再做 L2 归一化。它是**词片特征哈希**，不是神经网络语义向量；好处是离线、确定、无下载。接口与外部向量完全一致。
4. **相似度**：向量已归一化，余弦相似度退化为点积；全量扫描（精确 KNN），小规模资料足够。
5. **RRF 融合**：

   ```text
   score(d) = w_bm25 / (k + rank_bm25(d) + 1) + w_vec / (k + rank_vec(d) + 1)
   ```

   默认权重 0.55 / 0.45，`k=60`；每一路先取前 `max(top_k*4, 24)` 个候选，再按融合分排序取 `top_k`。RRF 只关心名次，不要求两路分数在同一量纲；输出里的 `score` 是 RRF 分，不是“概率”。哈希向量设置 0.10 的最低余弦阈值，避免无关问题也注入纯噪声。
6. **索引持久化**：`data/index.json` 保存 schema、构建签名（切片长度、重叠、向量签名）、时间、文档元数据、片段（含向量）和错误列表；`signature` 或文件哈希变化时才重建。
7. **增量判断**：扫描知识目录，计算每个文件 SHA-256 与当前索引文档哈希比较；成功解析的文档哈希 + 之前失败文件的哈希（含在 `errors[].sha256`）能覆盖当前指纹时，直接返回 `changed=false`。坏文件未变化不会反复重建；坏文件被修好或内容变化会触发重建。
8. **证据覆盖判定**（仅离线基线用于“是否拒答”）：
   - 把问题中的中文实词字符、英文单词/数字作为 `units`，检查它们在 Top 3 片段（标题 + 章节 + 正文）中的覆盖率；
   - 再把问题 bigram 词片在证据词片中的覆盖率作为“词组覆盖”；
   - 默认要求 **关键词覆盖 ≥ 72% 且词组覆盖 ≥ 45%**，才认为“足够”；
   - 这不是统计置信度，只是可解释的启发式门限；例如“公司是否在火星设有研发中心？”关键词覆盖看似尚可，但 `火星 / 星设 / 设研 / 研发 / 发中 / 中心` 等词组大量缺失，因此会拒答。

**读代码顺序**：`text.tokenize` → `retrieval.BM25Index` → `HashingEmbedder.embed` → `HybridRetriever.search` → `assess_evidence` → `KnowledgeBase.reindex`。

**验收**：`tests/test_text.py`、`tests/test_knowledge.py`、`tests/test_loaders_chunking.py`；`knowledge_ark search "年假" --json` 可看到 `bm25_rank/vector_rank/score`。

**易错点**

- RRF 融合分非常小（~0.01），不要拿它和余弦相似度或 BM25 原始分直接比较；证据面板把三者分开显示。
- 中文不分词而用 bigram 的优点是无需词典；**默认离线词法层现在有一定的同义/口语规则与数字归一，但仍不是通用语义理解**。超出规则表的改写（大量同义词、隐晦表达、跨语言）仍可能失败；生产环境建议替换为真实语义向量或用生成模型做查询改写。换问法评测集只说明“这些典型改写已覆盖”，不代表任意改写都能答。
- 修改 `KA_CHUNK_SIZE`、`KA_CHUNK_OVERLAP` 或向量提供方/模型后，需要 `reindex --force`。

---

### 阶段 4：带引用的回答与拒答

**目标**：回答中的每句事实都能回到片段；没有依据时克制地说“不知道”。

**技术栈**：规则打分、句子边界、JSON 输出结构、可选的受控生成式模型调用。

**工作流（离线 `extractive` 模式）**

1. 取检索结果 Top 3 进入回答候选池；若当前问题（例如追问）在这些片段里完全没有命中任何实词，就把候选池扩展到全部 Top K，避免“那病假呢？”的新主题落在第 4 名时找不到。
2. `split_sentences()` 把候选正文拆成句子/表格行；去掉列表符号；英文按句号空格断句。
3. 给每个句子打分：
   - 先按“命中的不同问题词片”在候选句中的文档频率做 IDF 加权：稀有词（如“账号/开通”）比常见词（如“新员工/入职”）更能区分句子；
   - 问题含“几天/多少/上限/标准”等数量意图时，含数量表达的句子加 1；
   - 越长的句子、越靠后的命中片段、越靠后的句子有轻微扣分；
   - 不因为同一个词重复出现就额外加分（否则“请病假……病假证明”这类长行政句会压过“每年享有 10 天带薪病假”）。
4. 取最多 2 个不重复且覆盖度足够高的句子；每个片段按首次出现顺序获得 `[1]`、`[2]` 等引用号。上面 1–4 步只用于**内部政策/资料问题**；纯日常对话和一般话题走第 10 节描述的 `chat` 路径，不要求引用。
5. 输出格式固定为“根据《标题》中的相关内容：” + 2 个带编号的条目；`citations` 里保存对应片段副本、章节、来源、分数和 `ref`；`evidence` 是全部 Top K（被引用者有 `ref`）。
6. 如果没有任何句子能与问题对齐：不拼接、不猜测，进入拒答，返回简短的“手头的资料里没找到相关内容，我就不乱猜了……”；再也不会输出带三条建议的固定长文。

**工作流（生成式 `ollama` / `openai_compatible`）**

1. 把 Top K 片段编号为 `[1]..[n]`，拼成 `【资料】...【用户问题】...`；带最近 6 条历史消息。
2. System Prompt 只允许使用资料、每个事实后必须带 `[编号]`，资料不足时**只输出** `INSUFFICIENT`。
3. 模型返回后，本地校验：
   - 没有引用编号 → 拒绝该回答；
   - 引用了小于 1 或大于本次 `n` 的编号 → 拒绝该回答；
   - `INSUFFICIENT` → 转入 ReAct 工具循环；
   - 校验通过 → `answer_mode=llm_rag`，记录 `生成式 RAG 作答` 轨迹。
4. 校验失败或模型端点异常：写入 `warnings`，走离线回退（有足够证据时给 `extractive_fallback` / `rag_fallback`），不会伪装成模型成功。
5. 模型上下文的编号与最终 `citations` 的 `ref` 一一对应，证据面板可直接点击正文编号定位。

**响应字段（这是之后所有前端/测试的契约）**

| 字段 | 含义 |
| --- | --- |
| `answer` | 最终给用户看的文本，抽取式回答含 `[n]` |
| `answer_mode` | `extractive_rag` / `llm_rag` / `extractive_agent` / `llm_agent` / `extractive_fallback` / `offline_chat` / `llm_chat` / `insufficient` / `max_steps` |
| `route` | `rag` / `agent` / `chat` / `insufficient` / `rag_fallback` / `max_steps` |
| `citations` | 被回答直接引用的证据（含 `ref`、章节、来源、三类分数）；`route=chat` 时为空数组，属正常情况 |
| `evidence` | 本次召回的全部片段；被引用的有 `ref`，其他为 `null` |
| `retrieval` | `coverage`（关键词）、`lexical_sufficient`（离线门槛是否通过）、`sufficient`（最终是否按 RAG 作答）、`reason`、`returned`、`top_k` |
| `trace` | 每步 `step/kind/label/detail/duration_ms/data`；`kind` 有 `retrieve/action/model/answer/warning/follow_up/intent` |
| `warnings` | 回退、引用校验失败、最大步数等提示 |
| `timing_ms` | `total/retrieval/llm/tool` |
| `session_id` | 持久化时的会话 ID；`persist=false` 时为 `null` |

**验收**：`tests/test_agent.py` 的 `ExtractiveAgentTests` 与 `LLMAgentTests`；换问法见 `tests/test_query_normalize.py`、`tests/test_conversation.py`。离线 CLI 示例见 `examples/sample-output/ask_answer.json` 与 `refusal_answer.json`；真实模型示例见 `examples/sample-output/real-model/real_rag.json` 与 `real_refusal.json`。

**易错点**

- 离线抽取式是“摘录原文”不是“改写总结”；它的优点是几乎不会凭空编造，代价是读起来不如生成式流畅。
- 关键词覆盖 90% 不代表“90% 正确”；它只表示问题和证据的字面重合。这个指标必须在答辩时讲清楚。
- 生成式模型仍可能在“有资料可依”的情况下错误归因；本地编号校验只保证引用对象存在，不能保证逻辑绝对正确，因此保留原文供人工核对、并建议做人工评测。

---

### 阶段 5：ReAct Agent 与工具

**目标**：当私有知识库不足时，Agent 能决定查什么工具、看观察结果、再决定下一步；同时过程有边界、可审计、出错可回退。

**实际工具**

| 工具 | 作用 | 输入 | 说明 |
| --- | --- | --- | --- |
| `local_search` | 再次检索知识库 | `query`, `top_k` | 结果可回收为 `citations`，最多引用 3 个片段 |
| `read_document` | 按文档 ID 读取相邻片段 | `doc_id`, `offset`, `limit` | 核对上下文 |
| `current_time` | 获取当前时间 | `timezone` | Python `zoneinfo`，默认 `Asia/Shanghai` |
| `calculator` | 算术计算 | `expression` | AST 白名单求值，支持 `+ - * / // % **`、括号、`sqrt/abs/round/min/max`；**不执行任意代码** |
| `web_search` | 联网检索（可选） | `query` | 需 `KA_ENABLE_WEB_SEARCH=true` 与 `KA_SEARCH_ENDPOINT`（SearXNG 兼容 JSON）；默认关闭 |
| `weather` | 当前天气（可选） | `city` | 需 `KA_ENABLE_WEATHER=true`；访问 wttr.in 兼容接口；默认关闭 |

**工作流：生成式 ReAct**

1. 初始 RAG 尝试后（或初始没有召回到证据、或用户直接要求实时工具）进入 ReAct 循环。
2. System Prompt 写明可用工具、参数 Schema、当前时间、最大步数；要求模型**只输出一个 JSON**：

   ```json
   {"reason":"一句简短的决策摘要","action":"calculator","input":{"expression":"5+3"}}
   ```

   或

   ```json
   {"reason":"一句简短的决策摘要","action":"final","input":{"answer":"……"}}
   ```

   `reason` 是短决策摘要，不是长篇隐藏思维链；本项目不要求模型输出、也不展示内部推理过程。
3. 解析 JSON（容忍代码围栏）→ 校验 `action` 是否存在 → 调用工具注册表 → 把结果序列化成 `【观察】` 追加给模型 → 下一轮。
4. 达到 `max_steps`（默认 6），或连续两次格式错误：停止并返回 `max_steps`，不拼造最终答案。
5. `final` 时，如果工具期间有 `local_search` 结果，追加“参考资料（来自工具检索）”；引用列表也会被写入 `citations`。
6. 工具异常/未知工具会变成观察，让模型可以改选；每次调用写一条 `trace(kind="action")`，保存 `tool/input/reason/ok/observation`。
7. 任何模型 HTTP 失败（`ProviderError`）都会带 `warnings` 回退到离线路径。

**工作流：离线规则规划器（默认模式）**

没有生成模型时，不需要假装模型在思考。`detect_direct_intent` 只做有限的确定性识别：

- 明确的算式 + “计算/等于多少/合计”等 → 调 `calculator`；
- “现在/今天/当前 + 几点/时间/日期/星期几” → 调 `current_time`；
- 启用天气且能提取城市 → 调 `weather`；
- 否则若有足够证据 → 抽取式 RAG；若没有证据但启用了联网检索 → `web_search`；否则拒答。

这解释了为什么默认离线模式也能演示“工具调用”：它不是自主推理，而是可测试的规则规划器；真正的“自主选择工具”在配置模型后由 ReAct 提示词和 JSON 循环完成。

**安全取舍：为什么没有“执行任意 Python”工具**

图片里提到 Python 工具。本项目将“计算”收窄为 AST 白名单算术求值，原因：

- 任意 Python 等于任意本机代码执行，网页上传的问题或提示注入都可能诱导执行危险操作；
- 真正的代码执行需要容器/子进程沙箱、CPU/内存/网络限制、工作目录隔离与审计，单机本地演示不应草率开放；
- 升级路线会给出“独立容器 + 只读挂载 + 超时 + 禁止网络”的版本，而不是在默认进程里 `exec()`。

**验收**：`tests/test_agent.py` 用 `ScriptedLLM` 覆盖：RAG 校验、`INSUFFICIENT` → 多步 ReAct、未知工具恢复、最大步数、无效 JSON、ProviderError 回退、工具证据引用；`tests/test_providers_tools.py` 用本地 HTTP 桩服务验证 Ollama/OpenAI 兼容请求格式，以及联网/天气工具解析。

**易错点**

- 工具调用失败是“观察失败”，不是直接让进程崩溃；也不应把失败结果编成成功。
- `max_steps` 和输出格式校验是安全阀，不是可选项。
- 默认 `KA_ENABLE_WEB_SEARCH=false` / `KA_ENABLE_WEATHER=false`；未启用时工具**不注册**，避免模型尝试不可用工具。

---

### 阶段 6：会话记忆与模型适配

**目标**：让追问能理解上下文，同时可以按需切换真实模型和真实向量。

**SQLite 表结构**

```sql
sessions(id TEXT PRIMARY KEY, title TEXT, owner_id TEXT DEFAULT 'local', created_at TEXT, updated_at TEXT)
messages(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id TEXT REFERENCES sessions(id) ON DELETE CASCADE,
  role TEXT CHECK(role IN ('user','assistant','system')),
  content TEXT,
  meta_json TEXT,
  created_at TEXT
)
```

**工作流**

1. 请求持久化时调用 `MemoryStore.ensure_session(session_id, question, owner_id=...)`；网页传入登录用户 ID，CLI 默认 `local`。不确定会话 ID 会创建，标题为问题前 28 字；同一个 ID 若属于别人会抛出 `SessionAccessError`。
2. 在加入当前消息前取最近 8 条历史与上一条用户问题；`rewrite_followup` 用保守启发式判断追问（“那/如果/它/呢”等，长度 ≤36），把上一问与当前问合并为 `resolved_query` 供检索。
3. 即使检索用 `resolved_query`，抽取式回答的句子选择仍以**当前问题**为主，这样“那病假呢？”会优先选病假句，而不是再复述年假。
4. 回答完成后把用户消息、助手消息（`meta_json` 保存完整响应）写入 SQLite；网页刷新后 GET 会话可以恢复。所有列表、读取、历史和删除都会按 `owner_id` 过滤；旧版 v1 数据库启动时用 `ALTER TABLE` 迁移，历史本地会话归默认 `local` 用户。
5. 没有 `--session` 的 CLI `ask` 不落库（`persist=false`）；网页端总是持久化。
6. `MemoryStore` 每次操作新建连接、启用外键，删除会话时级联删除消息。

**模型适配**

| Provider | 生成接口 | 请求要点 |
| --- | --- | --- |
| `extractive` | 无 | 纯离线；`build_llm` 返回 `None` |
| `ollama` | `POST {base}/api/chat` | `model`, `messages`, `stream:false`, `options.temperature:0.1`；JSON 模式加 `format:"json"`；读取 `message.content` |
| `openai_compatible` | `POST {base}/chat/completions` | 默认 base 需带 `/v1`；可带 Bearer API Key；JSON 模式用 `response_format`；读取 `choices[0].message.content` |

向量适配：

- `hashing`：本地、无网络、384 维、可复现；
- `ollama`：`POST {base}/api/embed`，批量 16 条，读取 `embeddings`；
- `openai_compatible`：`POST {base}/embeddings`，批量 32 条，按 `data[].index` 排序，读取 `embedding`；向量做 L2 归一化。

**在本地接真实模型**

```dotenv
# Ollama
KA_LLM_PROVIDER=ollama
KA_LLM_MODEL=qwen2.5:7b
KA_LLM_BASE_URL=http://127.0.0.1:11434

# 或 vLLM / OpenAI 兼容
KA_LLM_PROVIDER=openai_compatible
KA_LLM_MODEL=Qwen/Qwen2.5-7B-Instruct
KA_LLM_BASE_URL=http://127.0.0.1:8000/v1
```

切换后运行 `.\scripts\run.cmd doctor` 确认配置，再提问。若同时切换向量提供方，先 `reindex --force`。**本机已用 llama.cpp 的 OpenAI 兼容 `llama-server` 真实跑通 Qwen2.5-3B-Instruct（Q4_K_M）：RAG 能带 `[1]` 通过引用校验，通用对话自然，内部资料不足时能短拒答，计算器工具能返回 574。** Ollama/vLLM 与更大模型的对比仍未测；协议契约测试继续保留。

**验收**：`tests/test_memory.py`、`tests/test_agent.py` 的 `LLMAgentTests`、`tests/test_providers_tools.py` 的 `ProviderTests`；账号表与会话归属的细节见第 10.3 节。

---

### 阶段 7：本地 HTTP API 与流式 WebUI

**目标**：从命令行走向可演示的成品界面，同时让接口可测试、可替换。

**HTTP 接口**

| 方法与路径 | 作用 | 说明 |
| --- | --- | --- |
| `GET /`、`GET /assets/*` | 静态页面与资源 | 公开；HTML 内含登录层，静态根目录做路径约束，带 CSP |
| `GET /api/health`、`GET /api/auth/options` | 健康检查 / 登录页选项 | 公开；options 只在默认演示密码未改时返回演示密码 |
| `POST /api/auth/login` | 登录 | 校验 PBKDF2 密码，设置 `HttpOnly; SameSite=Lax` Cookie |
| `POST /api/auth/logout`、`GET /api/auth/me` | 退出 / 当前用户 | 需登录 |
| `GET /api/bootstrap` | 首屏一次取全 | 需登录；返回 `user`、`permissions`、当前用户会话、资料、工具与配置（不含密钥） |
| `GET /api/sessions`、`GET/DELETE /api/sessions/{id}` | 会话列表/详情/删除 | 需登录，且只返回当前 `owner_id` 的会话；别人的会话返回 404 |
| `GET /api/documents`、`GET /api/documents/{id}` | 资料列表与全文 | 任意登录角色可读；详情接口返回 `document` 与全部 `chunks`，供网页“阅读全文” |
| `POST /api/documents?filename=...`、`DELETE /api/documents/{id}`、`POST /api/reindex` | 资料管理 / 重建索引 | **仅老板 (`admin`) 或经理 (`manager`)**；员工调用返回 403 |
| `POST /api/chat` | 普通 JSON 回答 | 需登录；与 CLI 响应结构相同，会话归属当前用户 |
| `POST /api/chat/stream` | NDJSON 流式回答 | 需登录；每行一个事件：`stage`、`token`、`result`、`error` |

**流式协议**

```json
{"type":"stage","stage":"retrieve","status":"start","label":"正在检索知识库","detail":"BM25 + 向量 · RRF 融合"}
{"type":"stage","stage":"retrieve","status":"done","label":"检索完成","detail":"……"}
{"type":"token","text":"根据《员工假期与"}
{"type":"result","data":{"answer":"……","citations":[],"trace":[]}}
```

注意：当前服务器在**答案计算完成后**按 14 字符一块发送 `token`，这是真实的 HTTP 流式传输，但不是模型推理过程中的原生 token 流；未来接 Ollama/OpenAI 时可在 Provider 外层改成上游流式转发。

**服务安全**

- 默认只绑定 `127.0.0.1`，并启用本地账号（老板 / 经理 / 员工）；无登录访问业务 API 返回 401，员工调用管理接口返回 403。README 仍明确不要直接暴露公网；演示账号体系不等同于公网身份系统。
- JSON 请求体上限 128 KB，上传默认 12 MB；过大请求返回 413，并尽量排空小超限请求体，避免客户端看到连接重置。
- 上传文件名会去掉路径部分、替换非法字符、处理 Windows 保留名（`CON.md` → `_CON.md`）；删除前用 `resolve()` 校验目标在知识目录内，拒绝路径穿越。
- 静态资源解析后校验 `is_relative_to(static_root)`。
- 安全响应头：`X-Content-Type-Options`、`Referrer-Policy`、`X-Frame-Options`、CSP（`default-src 'self'`、只允许同源脚本与连接）。
- Office zip 检查成员数与解压总大小；不在服务器上执行上传内容。

**网页设计与实现**

- 布局：登录页（品牌区 + 表单 + 一键填入演示账号）→ 登录后进入深绿色侧栏（会话、知识库状态）+ 中间对话区（欢迎页、消息、输入框）+ 右侧 Inspector（证据/轨迹）；顶部显示当前用户与角色、退出按钮。
- 无框架状态由 `state` 统一管理：`bootstrap`、`documents`、`sessions`、`activeSessionId`、`messages`、`activeResult`、`streaming` 等。
- 发送消息：`fetch('/api/chat/stream')` → 读取 `ReadableStream` → `TextDecoder` 按行拆 NDJSON → `handleStage` 更新阶段 → `token` 累积到待完成消息 → `result` 应用完整元数据。
- 证据与轨迹：`renderInspector()` 根据 `citations/evidence/web_results/trace` 生成卡片；点击正文 `[n]` 会打开 Inspector、切到证据并滚动高亮对应卡片。
- 资料库：`openDocsModal()` 打开弹层，所有角色都能点“阅读全文”看完整 `chunks`；`renderPermissions()` 根据 `permissions.manage_documents` 仅对老板/经理显示上传区、删除和重新索引按钮，员工显示只读提示。JS 中也有 `isManager()` 守卫，但真正安全边界在服务端 403。
- 无障碍与细节：显式按钮标签、焦点样式、`aria-live`、Esc 关闭、Ctrl+K 新建对话、移动端侧栏/抽屉、浅色高对比主题；媒体查询在 ≤1179px 将 Inspector 改为右侧抽屉，在 ≤900px 将侧栏改为左侧抽屉。
- UI 文案与功能一致：如果模型未配置，界面显示“离线模式 · 知识问答 + 日常对话”，不会暗示在调用大模型；日常对话卡片显示“日常对话 · 轻松交流”，证据面板标明“这是一次日常对话”；`warnings` 会在回答下方和 Inspector 里提示“已回退”。

**真实浏览器验证**：无头 Edge + DevTools Protocol（`scripts/ui_smoke.mjs`）实测：

- 登录页出现 3 个演示账号；点击“经理”自动填入并登录，侧栏显示“管理资料”；退出后用“员工”登录，侧栏只显示“查看资料”，上传区/重建索引/删除按钮不可见；
- 经理打开资料库有 12 行资料，可进入“阅读全文”看到 6 个片段；员工同样可以读同一篇全文，直接 `fetch('/api/reindex')` 得到 403；
- 点击“年假”卡片得到带引用回答，`.cite-ref` 可点击，证据卡 5 张（1 个被引用 + 4 个其他召回），轨迹 2 步；
- 计算器问题得到 574，轨迹包含“工具 · 安全计算器”和“决策摘要”；
- 输入“你好！”得到自然问候，轨迹出现“识别为日常对话”，证据面板为“这是一次日常对话”；输入换问法“在北京出差住酒店，一晚最多能报多少钱？”得到 600 元；
- “火星研发中心”问题显示“证据不足 · 已拒答”，证据面板给出“本次没有足够证据”和缺失词组；
- 390×844 移动端 `scrollWidth=390`，侧栏隐藏，Inspector 默认关闭，页面无横向溢出；全流程 `pageErrors=[]`。

截图：

![首页](screenshots/ui-home.png)
![登录页](screenshots/ui-login.png)
![带引用的回答](screenshots/ui-answer.png)
![日常对话](screenshots/ui-chat.png)
![工具调用轨迹](screenshots/ui-tool.png)
![经理资料管理](screenshots/ui-library.png)
![员工只读资料库](screenshots/ui-employee-library.png)
![资料全文阅读](screenshots/ui-document.png)
![移动端首页](screenshots/ui-mobile.png)

**验收**：`tests/test_web_api.py` 覆盖静态资源、安全头、路径穿越、健康检查、会话生命周期、追问、流式事件、请求校验、上传/删除/重索引、超限拒绝；`tests/test_web_auth.py` + `tests/test_auth.py` 覆盖登录、角色、Cookie、403 与会话隔离；`scripts/ui_smoke.mjs` 负责真实浏览器检查。

---

### 阶段 8：测试、评测与技能打包

**目标**：让“它能跑”变成“有证据地它能跑”，并把可安装的 Skill 包做出来。

**测试金字塔（实际文件）**

| 文件 | 主要覆盖 |
| --- | --- |
| `tests/test_text.py` | 分词、问题词剥离、追问、软换行、句子切分、计算器白名单/注入拒绝 |
| `tests/test_loaders_chunking.py` | Markdown/HTML/CSV/JSON/编码/DOCX/XLSX/PPTX/PDF、坏文件、切片与重叠 |
| `tests/test_memory.py` | 会话持久化、历史窗口、排序、标题截断、级联删除、非法 ID、`owner_id` 隔离、v1→v2 自动迁移 |
| `tests/test_knowledge.py` | 索引持久化、增量更新、坏文件不阻断、配置变化、上传去重/保留名/路径穿越、删除保护、嵌入服务失败保留旧索引 |
| `tests/test_agent.py` | 抽取式响应结构、追问、拒答、时间/计算器、LLM 引用校验、ReAct 多步、ProviderError 回退、最大步数、未知工具 |
| `tests/test_providers_tools.py` | 本地 HTTP 桩：Ollama/OpenAI 兼容生成与向量、鉴权、错误响应、联网/天气工具、工具注册 |
| `tests/test_web_api.py` | HTTP 全链路、NDJSON 流、上传校验/限额/路径穿越、会话、安全头 |
| `tests/test_eval_cli.py` | 指标、CLI 子命令、JSON 输出、多轮会话、评测落盘 |
| `tests/test_query_normalize.py` | 中文数字单位、同义/口语改写、礼貌前缀、41 题回归（包含换问法集） |
| `tests/test_conversation.py` | 日常对话意图、内部问题守卫、个人吐槽/求助与内部问题的区分、离线短句、客服腔过滤、LLM 对话、模型失败回退、内部未知问题不会被“聊天化” |
| `tests/test_questions.py` | 问题分类、稳定分组键、员工提问事件、工单去重/次数/人数、经理回复、升级老板、高频聚合与 FAQ 发布状态 |
| `tests/test_web_questions.py` | HTTP 闭环：员工首问→转经理→同问题合并→看板高频→经理回复→发布 FAQ→RAG 可引用；越权 403、未回复发布 409、经理答不了升级老板 |
| `tests/test_auth.py` | 密码哈希、种子账号、角色、会话 token 存储/吊销、用户创建校验 |
| `tests/test_web_auth.py` | 401/403、Cookie 属性、经理/老板管理、员工只读全文、会话隔离、自定义密码不泄露 |
| `tests/test_skill_package.py` | SKILL 元数据、README 章节、压缩包内容/排除项、**解压后独立 reindex + 提问** |

以上文件合计 **99 项**测试（第一轮 68 项 + 第二轮 22 项 + 第三轮 3 项 + 第四轮 6 项）。

运行：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -t . -v
```

**离线评测**

- 基础评测集：`examples/eval/cases.jsonl`，23 条，覆盖 12 份资料中的 8 份 Markdown、DOCX、XLSX、PPTX、PDF 与 3 道无答案题。
- 换问法评测集：`examples/eval/paraphrase_cases.jsonl`，18 条（16 道有答案、2 道拒答），专门覆盖同义词、口语化、数字单位、礼貌前缀和“换了说法仍不能硬答”的边界。
- 字段：`id`、`question`、`expected_source`、`expected_terms`、`expect_refusal`。
- 指标：
  - `retrieval_hit_rate`：期望来源是否进入 Top K；
  - `term_hit_rate`：回答是否包含全部要点词；
  - `citation_rate`：有答案的问题是否带引用；
  - `refusal_accuracy`：无答案题是否正确拒答且不引用；
  - `pass_rate`：以上条件的逐题综合；
  - `avg_latency_ms`：本题总耗时均值。
- 本地实测：基础 **23/23**、换问法 **18/18**，两套的四条核心指标均为 100%，平均约 2 ms。这个结果只代表**这些演示语料与典型改写上的离线回归**，不能外推到任意企业文档、任意改写或真实生成模型。
- 评测报告：`examples/sample-output/eval_report.json`、`examples/sample-output/paraphrase_report.json`。

**打包**

```powershell
.\.venv\Scripts\python.exe scripts\package_skill.py
```

它生成 `dist/knowledge-ark-skill-1.0.0.zip` 及 `.sha256`：

- 顶层目录 `enterprise-knowledge-agent/`，根有 `SKILL.md`；
- 包含运行包、演示语料、示例、测试、文档、截图、启动脚本；
- **不包含** `knowledge/uploads/`（用户上传与由工单发布的 FAQ 属于本机运行数据，不属于演示语料）；
- **不包含** `data/`、`memory.sqlite3`、`.env`、`.venv/`、`.tmp/`、`.git/`、`dist/`、`__pycache__`；
- 测试会把压缩包解到临时目录，独立运行 `python -m knowledge_ark reindex --force` 和 `ask --json`，确认 12 份资料 / 5 天年假答案。

**注意**：打包不是运行时的 `knowledge_ark` CLI 子命令，而是独立维护脚本；需要重新生成 zip 时使用上面的命令。若以后想统一入口，可在 `cli.py` 增加 `package` 子命令。

---

### 阶段 9：文档、截图与交付

**目标**：让别人（包括未来的你）能复现、能学习、能继续改。

1. [README.md](../README.md)：简短介绍、快速开始、使用方法、输入输出示例、结构、图片对应关系、测试、许可。
2. [SKILL.md](../SKILL.md)：Agent Skill 的入口说明和工作流契约。
3. 本文件：每阶段的技术栈、工作流、代码地图、踩坑和升级路线。
4. [验收报告](ACCEPTANCE_REPORT.md)：真实测试/评测/浏览器/打包记录。
5. `docs/screenshots/`：12 张真实界面截图 + `ui-smoke-result.json`（登录、经理/员工资料库、全文阅读、日常对话、RAG、工具、移动端、问题看板、我的提问等）。
6. `examples/sample-output/`：CLI 的完整 JSON 响应与评测报告。
7. 未执行任何 `git init / git add / git commit / git push`；`.gitignore` 是给未来准备的，不代表已经建立仓库。

---

## 4. 一次完整请求的生命线

以“员工入职满一年后，每年有几天年假？”为例：

1. **入口**：`run.cmd ask --json "…"` → `cli._command_ask` → `KnowledgeBase.ensure_ready()`（扫描资料、必要时重建索引）。
2. **记忆**：没有 `--session` 时 `persist=false`，不读写 SQLite；若带会话 ID 则取历史、合并追问、写入 user 消息。
3. **规范化与检索**：`resolved_query` 先经同义/数字规则 -> 去疑问词 -> 中文 bigram 分词 -> BM25 打分 + 查询哈希向量 -> 两路排序 -> RRF 融合 -> 取 Top 5；若是纯闲聊，则跳过检索直接走 `chat` 路径。
4. **证据判定**：Top 3 的标题/章节/正文计算关键词覆盖与词组覆盖 → 满足门槛。
5. **离线作答**：在召回片段的句子里按 IDF 加权后的不同词片命中、数量意图、位置和长度打分 → 选中“员工入职满一年但不满十年，每年享有 5 天年假；” → 分配 `[1]`。
6. **组装**：`answer`、`citations`、`evidence`、`retrieval`、`trace`、`warnings`、`timing_ms`、`created_at`。
7. **返回**：CLI 打印或 Web 端以 NDJSON 发送 token 和最终 result；如果 `persist=true`，附带把 assistant 消息和完整 `meta` 存入 SQLite。
8. **后续**：点引用号 → `focusEvidence(1)` → 右侧证据卡高亮；刷新页面 → localStorage 记的会话 ID → GET 会话 → 重建消息、证据、轨迹。

---

## 5. 命令与配置速查

```powershell
# 核心命令（Windows）
.\scripts\run.cmd reindex --force
.\scripts\run.cmd add .\my-doc.md
.\scripts\run.cmd search "年假 天数" --top-k 5
.\scripts\run.cmd ask "问题"
.\scripts\run.cmd ask --json "问题"
.\scripts\run.cmd ask --json --session study-1 "问题"
.\scripts\run.cmd documents
.\scripts\run.cmd eval
.\scripts\run.cmd eval --cases examples\eval\paraphrase_cases.jsonl
.\scripts\run.cmd doctor
.\scripts\run.cmd serve --port 8765
```

配置优先级：**真实环境变量 > `.env` > Settings 默认值**。常用键见 [.env.example](../.env.example)：

- 目录：`KA_DATA_DIR`、`KA_DOCS_DIR`
- 生成：`KA_LLM_PROVIDER`、`KA_LLM_MODEL`、`KA_LLM_BASE_URL`、`KA_LLM_API_KEY`、`KA_LLM_TIMEOUT`
- 向量：`KA_EMBEDDING_PROVIDER`、`KA_EMBEDDING_MODEL`、`KA_EMBEDDING_BASE_URL`、`KA_EMBEDDING_DIMENSIONS`
- 检索：`KA_CHUNK_SIZE`、`KA_CHUNK_OVERLAP`、`KA_TOP_K`、`KA_BM25_WEIGHT`、`KA_VECTOR_WEIGHT`、`KA_RRF_K`
- Agent：`KA_MAX_STEPS`、`KA_TIMEZONE`、`KA_ENABLE_WEB_SEARCH`、`KA_SEARCH_ENDPOINT`、`KA_ENABLE_WEATHER`、`KA_WEATHER_ENDPOINT`
- Web：`KA_HOST`、`KA_PORT`、`KA_MAX_UPLOAD_MB`
- 账号：`KA_AUTH_ENABLED`、`KA_AUTH_SEED_DEMO_USERS`、`KA_AUTH_SESSION_HOURS`、`KA_DEMO_ADMIN_PASSWORD`、`KA_DEMO_MANAGER_PASSWORD`、`KA_DEMO_EMPLOYEE_PASSWORD`

---

## 6. 毕设升级路线（按优先级）

这一节是“下一阶段可以怎么学、怎么改、怎么验收”。每一步都建议先开分支/备份，再改一个模块，并保留原有测试。

### 第 1 周：吃透现有实现，补真实模型实验

**技术栈**：Ollama 或 vLLM + Qwen。

**任务**

1. 安装 Ollama，`ollama pull qwen2.5:7b`；或按显存选择 1.5B/3B/7B；启动服务并确认 `http://127.0.0.1:11434/api/tags` 可访问。
2. 复制 `.env.example` 为 `.env`，设置 `KA_LLM_PROVIDER=ollama`、模型名、base URL。
3. `doctor` 确认配置 → 从 23 道基础题 + 18 道换问法题中抽若干题 → 记录 `answer_mode=llm_rag`/`llm_chat` 的比例、引用校验失败次数、耗时、典型错误。
4. 做一个对照表：离线抽取 vs Ollama 生成式，维度包括正确性、可读性、引用准确、拒答、时延、显存。

**验收**：至少 10 道有答案题 + 3 道无答案题；保存模型真实输出（不要用假输出写报告）；记录失败案例及原因。

**要读的代码**：`providers.py`、`agent.py` 的 `try_grounded_llm` 与 `run_llm_react`。

### 第 2 周：真实语义向量与 FAISS

**技术栈**：`sentence-transformers` 或 Ollama embedding（如 `bge-m3` / `nomic-embed-text`）+ `faiss-cpu`。

**任务**

1. 先实现/接入真实 embedding Provider（可以复用 `Embedder` 接口：`embed(texts)`、`signature`、`label`）。
2. 新增一个 `FaissVectorIndex` 替代 `VectorIndex`：`IndexFlatIP` 或 IVF；注意归一化与 `nprobe`；把索引保存为 `data/faiss.index` 或与 JSON 兼容的独立文件。
3. 保留 BM25，继续做 RRF；对比“BM25 only / 向量 only / 混合”的 Recall@5、MRR、时延。
4. 记录切换向量模型后的 `signature` 重新索引逻辑。

**验收**：在同一评测集上给出三组指标表；说明为什么混合优于单路（或不优于）；给出至少 2 个失败案例（同义词、数字、长表格）。

### 第 3 周：FastAPI + Gradio / 独立前端

**技术栈**：FastAPI、Pydantic、Uvicorn、Gradio（或保留现有原生前端只换后端）。

**任务**

1. 保持 `web/server.py` 里的接口路径和 JSON 契约不变，用 FastAPI 重写路由与校验。
2. 用 Pydantic 建模请求/响应；把 `KnowledgeBase` / `Agent` 作为依赖注入；使用 `StreamingResponse` 输出 NDJSON 或 SSE。
3. 若做 Gradio 前端：`gr.Chatbot` + 上传组件 + 自定义 JS 调 `/api/chat/stream`；若保留现有 UI，只需把 `fetch` 的地址指向 FastAPI 端口。
4. 补充 OpenAPI 文档页 `/docs`；保留测试，并新增接口冒烟脚本。

**验收**：原有 `tests/test_web_api.py` 的协议要点在 FastAPI 下也能通过（路径可能需换 TestClient）；网页可完成上传、提问、看引用、删除会话。

### 第 4 周：LangChain / LangGraph 对照实现

**技术栈**：LangChain 或 LangGraph、其 ChatOllama / ChatOpenAI、Retriever、Tool、Memory。

**任务**

1. 用 Retriever 封装 `KnowledgeBase.search`，用 `BaseChatModel` 接 Ollama/vLLM。
2. 用 LangGraph 画出节点：`retrieve → assess → (answer | tools → observe → plan) → validate → final`。
3. 将 ToolRegistry 中的工具改为 `@tool`；保留自己的引用校验节点，不要只依赖 Prompt。
4. 做双实现对照：代码行数、依赖、可控性、流式、调试便利、自动追踪/可视化。把“为什么自己实现/为什么用框架”讲清楚，比简单替换更有价值。

**验收**：同一批 41 题（23 基础 + 18 换问法）在新旧实现上的指标表；报告依赖数量与版本；保留原版测试不删。

### 第 5 周：安全代码执行、真实网络工具与更强检索

**技术栈**：Docker（或 Windows Sandbox/WSL）、受限子进程、HTTP 搜索/天气服务、可选 rerank。

**任务**

1. 若坚持做“Python 工具”：在**独立容器**中运行，禁止网络、只读挂载、限制 CPU/内存/超时，返回 stdout/stderr/退出码；默认关闭。绝不在服务进程直接 `exec()`。
2. 用你所在环境可访问的搜索服务实现 `KA_SEARCH_ENDPOINT`；或换为官方搜索 API。注意隐私：不要把企业敏感问题随意发给公共搜索。
3. 对 `web_search` / `weather` 做真实网络烟测与失败重试；保留本地桩测试。
4. 可选：加 rerank（如 bge-reranker）、hybrid 权重调参、按文档/部门过滤的 metadata 检索。

**验收**：安全测试（代码不能读本地文件/访问网络）、真实搜索 3 个问题、时延/费用记录。

### 第 6 周：扩评测、做对比实验与论文材料

**技术栈**：更大的评测集、人工标注、可能的 RAGAS/自定义评测、统计图表。

**任务**

1. 把评测从当前 41 条扩到 80–150 条，增加更多同义改写、跨文档、多跳、表格 OCR、无法回答、冲突文档、长对话追问与权限边界。
2. 对每道题人工标注：正确性、引用支撑性、检索是否命中、拒答是否合理、可读性（如 1–5 分）。
3. 统计各模式：抽取式、纯 BM25、混合、真实模型、不同 top_k、不同 embedding。
4. 整理论文图表：架构图、数据流、评测指标、错误案例、消融实验；把本指南的“图片到实现对应表”扩展为“实验设置”章节。

### 再往后可以做的方向

- 权限与多租户（文档级 ACL、按部门过滤、脱敏）；
- 真正 token streaming 与取消上游模型请求；
- OCR 与扫描 PDF、图片理解（对应图片里“多模态”）；
- 向量数据库替换与十亿级性能（Milvus/Chroma/FAISS IVF/PQ）；
- 文档版本、冲突检测、引用到页码/段落坐标的高亮；
- 反馈闭环：点赞/点踩 → 存 bad case → 离线回归 → prompt/检索迭代；
- 可观测性：OpenTelemetry、模型成本、token 统计、审计日志；
- 部署：Docker Compose、反向代理、鉴权、HTTPS、只读演示账号。

---

## 7. 答辩/面试常见问题速查

**Q1：这算 Agent 吗？默认明明没有大模型。**

A：Agent 的关键是把感知（检索/观察）、决策、动作（工具）连成闭环，并在边界内迭代。默认离线模式用**规则规划器**保留同样的工具注册/调用/观察/轨迹接口，但它不是自主 LLM 推理；配置 Ollama/OpenAI 兼容模型后，`run_llm_react()` 才是真正的模型自主选择工具。两者共用同一套边界、引用校验与可观测结构。我会在答辩时明确区分，不把规则规划器说成大模型推理。

**Q2：为什么 BM25 和向量都用，怎么融合？**

A：BM25 擅长专有名词、数字、条款原词；向量擅长（真实语义模型下）同义改写和泛化。RRF 只看两路排名，对不同量纲更稳：`w_bm25/(k+rank_bm25+1)+w_vec/(k+rank_vec+1)`。默认 k=60、权重 0.55/0.45；融合分不是概率。默认哈希向量只是离线基线，不是语义理解。

**Q3：中文没有分词，BM25 怎么算？**

A：连续中文按重叠 bigram 切分，英文按单词去停用词。优点是无需词典、对生僻专有词也能对齐；单纯 bigram 对字面不同的同义表达不敏感，所以本项目加了**可审阅的查询规范化层**（同义短语、口语规则、数字单位归一）来覆盖常见换问法；但规则表不是通用语义理解，升级方向仍是 jieba/真实语义向量并用评测比较。

**Q4：覆盖率 90% 就是 90% 正确吗？**

A：不是。它是我自定的启发式门槛，只表示问题实词/词片在 Top 片段中的字面覆盖；不表示事实正确率或模型置信度。它用于默认离线模式决定是否拒答；有生成模型时由模型阅读证据并输出 `INSUFFICIENT`，但我仍保留引用编号校验和人工复核。

**Q5：怎么防止大模型幻觉？**

A：多层：①先检索，资料不足走工具/拒答；②受控 Prompt 只允许用资料并标 `[编号]`；③本地校验引用编号范围与非空；④校验失败回退离线；⑤证据面板展示原句和来源；⑥工具结果不允许编造，错误以 Observation 返回；⑦评测集含无答案题。仍不能保证 100% 正确，所以保留人工核对和失败案例。

**Q6：为什么离线抽取式回答有时会选到第二相关句？**

A：它按“IDF 加权后的不同问题词片命中、数量意图、位置和长度”打分，没有真正语义理解。IDF 能让稀有词（“账号/开通”）比常见词（“新员工/入职”）更有区分度，但简短、模糊的问题“年假有几天”仍可能只列两个档位。我们通过更明确的提问、候选池和句子打分改进；真实语义选择留给生成模型升级。

**Q7：上传安全怎么做的？**

A：只接受支持的扩展名；先解析后写盘，避免坏文件污染；清洗文件名和路径、处理 Windows 保留名；原始上传有大小限制；裁剪超限请求；zip 检查成员数与展开大小；删除前 `resolve()` 确认在知识目录内；无任意代码执行；默认仅回环地址。本轮又加了**本地账号、老板/经理/员工角色、服务端 401/403、会话隔离**。生产还应加速度限制、密码找回/强制改密、HTTPS、杀毒与隔离存储。

**Q8：这个“流式”是真 token 流吗？**

A：不是模型推理原生流，是答案生成后按块发送的 NDJSON HTTP 流；阶段事件在计算时即时发出。真实低时延首 token 需要将 Ollama/OpenAI 的上游 streaming 透传进来，已列入升级路线。

**Q9：为什么不用 LangChain / FAISS / FastAPI / Gradio？不是图片要求吗？**

A：图片是目标蓝图；本次先做零依赖、可离线验收的参考实现，显式实现概念（工具循环、检索、HTTP、流式 UI），没有把没安装的框架写成已完成。升级路线保留了逐一替换的接口、步骤与验收标准；我能在面试中解释框架替我做什么、何时值得引入。

**Q10：增量索引是怎么判断的？**

A：按文件 SHA-256 与配置签名（切片参数、embedding 签名）比较；没有变化直接返回 `changed=false`；失败文件把哈希记在 errors 中避免反复重建；改动/新增/删除会重建当前索引。它不是 ANN 级别的增量，向量全量重算，数据量大时可进一步优化。

**Q11：为什么没有做真正的 Python 代码执行？**

A：任意 Python ≈ 任意本机代码执行。图片里提到 Python 工具，但安全默认应把能力收窄为 AST 白名单计算器；若要做代码执行，必须容器化、禁网、限资源、只读挂载、超时与审计。我在默认版选择安全，升级路线给出正确做法。

**Q12：如果两个文档冲突/同义词很多/全是表格怎么办？**

A：目前单版本语料，冲突会在检索中同时召回；没有自动冲突检测。表格按行转文本，大表/合并单元格可能丢结构；PDF 扫描件需 OCR。换问法评测现在覆盖了 18 类典型改写/拒答，但规则表之外的表达仍会失败；继续扩大评测是下一步。

**Q13：怎么避免“把所有问题都当闲聊”或者“闲聊被当成制度问题拒答”？**

A：分三层：①纯社交短句（你好/谢谢/讲个笑话/心情不好）在检索前就由 `detect_chat_intent()` 识别为 `chat`；②含公司/员工/制度/年假/报销/CEO 等内部线索的问题永远优先走 RAG，证据不足仍拒答或走工具，不交给通用聊天模型猜；③不含内部线索的一般话题才允许在检索不足后切换到通用对话。测试里专门用“公司是否在火星设有研发中心”确认不会被聊天兜底，用“李白是谁”确认会进入日常对话。

**Q14：员工能不能绕过网页按钮，直接调上传接口？**

A：不能。上传区/删除/重建按钮的隐藏只是界面层；`do_POST`、`do_DELETE` 在服务端先取当前登录用户，再调用 `_require_manager(user)`，员工角色直接返回 403。测试以员工 Cookie 直接请求 `POST /api/reindex`、`POST /api/documents`、`DELETE /api/documents/{id}` 全部拿到 403，同时员工可以 `GET /api/documents/{id}` 读到全文。会话也用 `owner_id` 在 SQL 层过滤。

**Q15：离线模式能“正常聊天”到什么程度？**

A：常见日常场景（问候、感谢、道别、自我介绍、关心近况、笑话、情绪倾诉、鼓励、吃喝和周末建议、简单自我介绍）现在用简短、口语化、确定性变化的回应，例如“你好”可能是“来了。今天怎么样？”或“在呢。怎么了？”，不再每次都是“我是知源，很高兴见到你……”。超出模板的开放域知识问题会诚实说明需要配置模型。配置真实模型后（本机已用 llama.cpp 跑通 Qwen2.5-3B-Instruct），`chat_answer()` 把开放对话交给模型；若小模型冒出客服套话，会被识别并换用更自然的离线短句。

**Q16：同义改写和“真正理解换问法”的区别？**

A：当前离线层是“可解释的规则归一 + 字面检索”，覆盖的是预设的典型同义短语/口语规则和数字单位；它不等于泛化的语义理解。任意改写仍应靠真实 embedding 或 LLM 查询改写，并用更大评测集验证。我把这三层写清楚，是为了避免把“18/18 换问法评测”夸大成“理解所有问法”。

---

## 8. 开发踩坑记录（真实发生的）

这些坑比“顺利跑通”更值得学习，答辩时也可以作为工程过程的证据。

1. **包源不可达 → 改走零依赖**：尝试 PyPI 与国内镜像均因 TLS/凭证问题失败，使我没法安装 FAISS、LangChain 等。因此没有继续等待安装，而是把检索、Agent、HTTP 都写成标准库实现；真实框架进入升级路线。这保证了本项目在本机可复现。
2. **PDF 生成与解析**：最初尝试用无头 Chrome 把 HTML 打印成 PDF，在受限环境下进程启动/等待异常；最终改成用标准库写一个 1 页 PDF：`STSong-Light` 中文 CID 字体、`ToUnicode` 映射，`pypdf` 能正确提取中文。随后发现 PDF 提取会引入软换行，句子被切断，于是又修了 `split_sentences()` 的软换行合并。
3. **“火星研发中心”被误答**：最初只按“关键词字符覆盖率”判断证据是否充分，问题里“公司/设有/研发”等字在概况里都能找到，导致 420 名员工的句子被当成答案。加入 bigram 词组覆盖率（≥45%）后正确拒答。这是“指标是启发式”的活例子。
4. **追问“那病假呢？”选错主题**：改写后的 query 让年假片段排第 1、病假片段排第 4，而句子选择最初只看 Top 3，导致拒答。修复：当 Top 3 完全不含当前问题的实词时，把候选池扩展到全部召回；同时句子选择以当前问题为主，而不是合并后的旧问题。
5. **“年假有几天”选到 15 天**：只按“年假”词片匹配时，短句“入职满二十年，每年享有 15 天年假”比长句更容易排前。加入数量意图加分、句子位置/长度惩罚，并去掉“重复词频奖励太强”的项；病假长证明句不再压过“每年享有 10 天带薪病假”。
6. **Windows PowerShell 执行策略阻止 `.ps1`**：新增 `run.cmd` 用进程级 `-ExecutionPolicy Bypass` 调 `run.ps1`，不改系统设置；随后 PowerShell 5.1 又因无 BOM 的 UTF-8 中文脚本把引号解析错，把 `run.ps1` 改为纯 ASCII（中文交由 Python 输出）。
7. **测试临时目录权限**：受 DSH Windows 沙箱影响，`tempfile.mkdtemp()` 产生的目录在后续创建子目录时被拒绝；测试辅助改为在项目 `.tmp/` 下用 UUID 直接 `mkdir`，继承工作区权限。生产代码不依赖测试辅助。
8. **截图半透明**：首次无头浏览器截图在 CSS 入场动画尚未结束时捕获，文字发虚；给截图工具加 500ms 稳定等待后重拍。这提醒我们“看到页面”也需要等动画/异步完成。

---

## 9. 推荐阅读顺序

如果你只有 1 小时：

1. 读 `README.md` 和本指南第 4 节。
2. 打开 `knowledge_ark/agent.py` 的 `answer()`，对照 trace 字段读。
3. 运行 `.\scripts\run.cmd eval` 和 `.\scripts\run.cmd ask --json "…"`。

如果你有 1 天：

1. `config.py` → `text.py` → `chunking.py` → `retrieval.py`。
2. 用 `pytest`/unittest 单独跑 `tests/test_agent.py`，故意把 `_MIN_TOKEN_COVERAGE` 改大/改小观察拒答变化。
3. 打开 `web/static/index.html` 对照 `app.js` 的 `sendQuestion` 读。

如果你要改毕设：

1. 先读 `docs/ACCEPTANCE_REPORT.md` 的“未验证/限制”。
2. 照着第 6 节逐周升级；每做一项，都保留原测试并在报告中放新旧对照。
3. 遇到问题先问：是检索没召回、证据门槛误判、生成不听话、引用校验失败，还是工具/服务问题？`trace` 和 `answer_mode` 会告诉你从哪层下手。

---

## 10. 第二轮迭代实录：自然对话、同义问法、角色权限

> 这一节记录用户实际试用后提出的三项反馈、根因、改法、验证与新的边界。它是后续学习和答辩时讲解“为什么这样设计”的一手材料。

### 10.1 三个问题与根因

| 用户反馈 | 根因 | 本轮修复 |
| --- | --- | --- |
| Agent 只会回答公司制度，不能正常聊天 | 所有问题都先检索，证据不足就拒答；没有“日常对话”意图与回应路径 | 新增 `conversation.py`、Agent 的 `chat` 分支、离线小对话模板、LLM 通用对话 Prompt；前端增加日常对话标识与引导 |
| 同一个意思换一种问法答不上来 | 离线检索只有字面 bigram/哈希，同义表达和口语化问法缺少词面重合；数字“一年/1年”词片不一致 | 新增 `query_normalize.py` 可解释规则层、数字单位归一、索引签名升级、抽取式句子 IDF 加权；新增 18 道换问法评测 |
| 员工看不到资料内容；上传应该只限老板/经理 | Web 没有账号和权限；资料只有列表/元数据，没有全文阅读接口；管理接口对所有人开放 | 新增本地登录（PBKDF2 + HttpOnly Cookie）、老板/经理/员工角色、服务端 401/403、会话隔离、`GET /api/documents/{id}` 全文接口、员工只读资料库 |

### 10.2 自然对话路径：既不冷场，也不乱答内部问题

**问题分流顺序（`agent.answer`）**

```text
1. 若是明确的时间/计算/天气请求 → 直接进入工具路径（不闲聊）
2. 若是纯社交短句：你好 / 谢谢 / 讲个笑话 / 我今天有点累
   → chat 路径（跳过知识库检索，不要求引用）
3. 其他问题 → 先做同义规范化 + 混合检索
   a. 证据充分（内部资料）→ 抽取式/生成式 RAG + 引用
   b. 证据不足 + 含公司内部线索 → 工具（联网等）→ 仍无依据则拒答
   c. 证据不足 + 无内部线索（“李白是谁”“推荐一本好书”）
      → 通用对话：离线诚实说明 / LLM 自然回答
```

**为什么需要“内部线索守卫”**

- `is_general_conversation()` 先检查 `looks_like_internal_question()`：只要出现“公司、员工、制度、年假、报销、CEO、经理、采购、密码、访客……”等内部线索，就**不允许**用通用聊天回答内部事实问题；检索不足仍走 `insufficient` / 工具。
- 例：“公司午饭时间是几点？”含“公司”→ 内部问题 → 不在资料里就拒答；“今天中午吃什么？”无内部线索 → 日常话题 → 给出午饭建议。
- 例：“CEO 的生日是哪一天？”含 `ceo` → 拒答；“李白是谁？” → 通用对话。
- 纯社交短句（“你好”）在检索前分流，避免被“知识库无依据”拒答；但“谢谢你，那年假有几天？”不再是纯感谢短句，会去掉礼貌前缀后进入 RAG。

**离线模式**：`offline_chat_reply()` 用确定性模板回应问候、感谢、道别、自我介绍、近况、笑话、情绪、鼓励、吃喝和休闲建议；模板会依据“早上好”等字样做简单变化，也会在不认识“李白”时坦诚说超出离线范围，并提示配置模型。它不是假装装了一个大模型。

**生成式模式**：`chat_answer()` 使用独立的通用对话 System Prompt，不带引用约束、不强迫把话题拽回制度，也不允许编造内部规定或声称实时信息；模型失败时带 `warnings` 回退离线模板。纯社交快路径的 `trace` 只有 `intent` 和 `answer`；检索不足后切换的一般话题会保留真实发生的 `retrieve` 步骤，再出现 `intent` 和 `answer`，不会伪造或抹掉检索记录。

**结果约定**

- `answer_mode=offline_chat` / `llm_chat`，`route=chat`，`citations=[]`。
- 前端：回答状态显示“日常对话 · 轻松交流”；助手模式显示“离线模式 · 日常对话”或“通用对话 · 自然交流”；Inspector 的证据页显示“这是一次日常对话”，不显示“本次没有足够证据”。
- 会话历史里也保存对话，因此 LLM 模式下的多轮日常聊天能利用上下文；离线模式则至少能在会话里留下记录。

**验收**：`tests/test_conversation.py` 10 项（意图、守卫、短句语气、客服腔检测/过滤、离线回复、LLM 对话、失败回退、内部未知仍走 Agent）；真实浏览器在真实模型下点击“你好！”得到“嗨！咋样？”之类的自然问候，`traceText` 包含“识别为日常对话”；“李白是谁”走 `llm_chat` 并直接回答而不是制度拒答；`tests/test_query_normalize.py` 的 41 题回归仍通过。

### 10.3 换问法层：可解释规则 + 数字对齐 + IDF 句子打分

**三层规范化，顺序很重要**

1. **口语/句式正则**：如“住酒店一晚最多能报多少钱”中的“最多能报多少钱”→“报销上限”；“上班晚到会被扣钱吗”→“迟到怎么处理”；“要干满多久才能休年假”→“入职满年假”；“病假是带薪的吗”→“带薪病假”；“什么时候开”去掉时间疑问。
2. **同义短语表**（长词优先、英文用词边界）：年休假 → 年假；住酒店/酒店费用 → 住宿/住宿费；报账 → 报销；晚到/早走 → 迟到/早退；在家办公 → 远程办公；新人/报到 → 新员工/入职；口令/外泄 → 密码/泄露；货比三家 → 比价；全员大会 → 全员会；外部学习 → 外部培训；等等。
3. **中文数字单位归一**：`normalize_numeric_units()` 把“一年、三十天、十二个月、三个工作日”变成“1年、30天、12个月、3个工作日”；只处理数字后紧跟量词的情况，“一线城市/统一标准”不受影响。这个函数同时用于**文档分词**与问题，让“一年”与“1年”参与同一套词片。

之后 `strip_question_filler()` 去掉“请问/是多少/如何/可以/吗”等疑问套话与句首礼貌语（“谢谢你，”），并去掉中文词之间因删除疑问词留下的空格（“迟到 处理”→“迟到处理”），避免 bigram 跨不过空格。因为分词输入变了，`HashingEmbedder.signature` 从 `hashing:384:v1` 升到 `v2`；加载旧 `data/index.json` 会自动判定过期并重建，不需要用户手工清缓存。

**实测的改写轨迹**

| 原问题 | 规范化后的检索焦点（节选） | 结果 |
| --- | --- | --- |
| 在北京出差住酒店，一晚最多能报多少钱？ | 在北京出差住宿 每晚报销上限 | 北京一线城市住宿上限 600 元 [1] |
| 发现口令外泄第一反应该做什么？ | 发现密码泄露该做 | 立即停用相关会话并修改密码 [1] |
| 上班晚到会被扣钱吗？ | 迟到处理 | 30 分钟内按 0.5 天事假处理 [1] |
| 谢谢你，那年假有几天？ | 年假 | 入职满一年每年 5 天年假 [1] |
| 公司买东西达到多少钱就要货比三家？ | 公司采购达到比价 | 采购达到 5,000 元须三家比价 [1] |

**抽取式回答的 IDF 加权**

问题“新人第一天报到要开通哪些账号？”里，“新员工/入职/当天”在入职指南的多个候选句都出现，“开通/账号”只在一个句子出现。改为按候选句中的文档频率做 IDF 加权后，后者获得更高权重，正确选中“人力资源部会办理工牌，发放办公电脑，并开通邮箱、OA、即时通讯和代码仓库账号”；这比单纯数“命中了几个词”更合理。代价仍是无语义理解——不要用这个例子声称能处理所有复杂问题。

**评测与边界**

- `examples/eval/paraphrase_cases.jsonl` 共 18 条：16 道有答案（年假、病假、北京住宿、餐补、报销时限、远程办公、采购比价、密码外泄、访客、入职账号、项目复盘、全员会、航班延误、外部培训、迟到处理、礼貌前缀）+ 2 道应拒答（月球办公楼、董事长星座）。
- 实测 **18/18**；基础集仍 **23/23**；两套评测四条率（检索命中、要点命中、引用覆盖、拒答准确）均为 100%。
- **规则表不是通用语义理解**：没覆盖的同义表达、隐晦说法、跨语言改写仍可能失败。真正泛化应改用真实 embedding 或让 LLM 做查询改写；评测集只是“这些典型问法已回归通过”的证据。

**如何扩展**：在 `query_normalize.py` 的 `_QUERY_PATTERNS` 或 `_PHRASE_ALIASES` 加规则 → 在 `tests/test_query_normalize.py` 加单元测试 → 在 `examples/eval/paraphrase_cases.jsonl` 加带来源/要点的题 → 运行两套 eval；不要只凭一个例子就宣布“任意换问法都行”。

### 10.4 本地账号、角色与服务端权限

**角色能力矩阵**

| 能力 | 老板 admin | 经理 manager | 员工 employee |
| --- | :---: | :---: | :---: |
| 对话（知识问答/日常聊天） | 是 | 是 | 是 |
| 查看资料列表与全文 | 是 | 是 | 是 |
| 查看/删除自己的会话 | 是 | 是 | 是 |
| 查看/继续别人的会话 | 否 | 否 | 否 |
| 上传资料 / 删除资料 / 重建索引 | 是 | 是 | **否（服务端 403）** |

**数据模型（`data/auth.sqlite3`）**

```sql
users(id PK, username UNIQUE, display_name, role CHECK IN
      ('admin','manager','employee'), password_hash, salt, active, created_at)
auth_sessions(token_hash PK, user_id FK -> users, created_at, expires_at INTEGER)
```

- `hash_password()`：16 字节随机盐 + PBKDF2-HMAC-SHA256（200,000 次），存 64 位十六进制 hash 与 salt；不存明文。
- 登录成功后生成 `secrets.token_urlsafe(32)` 的随机 token；数据库只存 `SHA-256(token)`；原始 token 只在 `Set-Cookie: ka_session=…; HttpOnly; SameSite=Lax; Path=/; Max-Age=…` 里交给浏览器 JS 读不到。
- `POST /api/auth/login`、`POST /api/auth/logout`、`GET /api/auth/me`、`GET /api/auth/options`；其他 `/api/*`（除健康检查）都先 `_require_user()`，无/过期/伪造 Cookie → 401。
- 首次启动且用户表为空时种子写入 `admin/admin123`、`manager/manager123`、`employee/employee123`；可用 `.env` 的 `KA_DEMO_*_PASSWORD` 覆盖；如果已存在用户不会重置。默认演示密码未改时登录页可点击填入；改过之后服务端 `auth_options()` 不返回密码。
- 管理接口（上传/删除/重建索引）在服务端执行 `_require_manager(user)`，员工 403；页面隐藏按钮只是 UX，不是安全边界。
- `GET /api/documents/{id}` 对任意登录角色开放，返回完整 `chunks`；网页“查看资料/管理资料”打开同一个资料库弹层，员工版本没有上传区、删除按钮和重建按钮，有只读提示和“阅读全文”。
- 会话表加 `owner_id`：网页每次 `ensure_session(..., owner_id=user.id)`、`get_session/delete_session/list_sessions` 都带 owner 过滤；跨用户访问返回 404。旧 v1 数据库启动时加列并把旧会话归 `local`。

**界面**

- 登录页（`ui-login.png`）：左侧是品牌与权限说明，右侧是账号/密码表单和三个演示账号“点击填入”。未登录时 `#app` 隐藏，不泄露应用数据。
- 顶栏用户胶囊 + 退出按钮：显示“李经理 / 经理”“小星 / 员工”。退出会清除当前浏览器 cookie 并回到登录页；重新登录另一个角色不会看到上一个角色的消息（本地状态在 `enterApp()` 重置，服务端列表也按用户过滤）。
- 资料库（`ui-employee-library.png`、`ui-employee-document.png`）：员工只能看到“查看资料”和“阅读全文”；经理/老板看到“管理资料”、上传区、删除图标和“重新索引”。管理员还可以在全文阅读页返回列表。

**验收**：`tests/test_auth.py` 4 项、`tests/test_web_auth.py` 4 项，覆盖密码哈希/不存明文、角色、登录 Cookie 属性、错误密码、退出后 401、经理/老板管理成功、员工管理 403、员工读取全文、跨用户会话 404、自定义密码不泄露。真实浏览器 E2E 用经理和员工两个账号重复验证并记录在 `ui-smoke-result.json`。

**已知边界**：没有用户管理后台、改密/找回密码流程、登录失败限速/锁定、CSRF token（SameSite=Lax + 仅本地可降低风险）、多租户或文档级 ACL。演示账号不应直接用于公网；正式上线应改默认密码、启用 HTTPS（Cookie 加 `Secure`），并补上这些能力。

### 10.5 本轮验收摘要

| 项目 | 本轮结果 |
| --- | --- |
| 单元/接口测试 | **99 / 99** 通过（第一轮 68 + 第二轮 22 + 第三轮 3 + 第四轮 6） |
| 基础评测 | **23 / 23** 通过 |
| 换问法评测 | **18 / 18** 通过 |
| 真实浏览器 E2E | 经理登录/管理、员工只读/管理 403、日常对话、换问法、RAG 引用、工具、拒答、资料全文、员工未答问题转经理、经理看板回复、员工“我的提问”看到回复、移动端全部通过；`pageErrors=[]` |
| 截图 | 12 张：登录、首页、RAG、日常对话、工具、经理资料库、全文阅读、员工只读库、员工阅读、问题看板、我的提问、移动端 |
| 真实模型 | **本机 llama.cpp + Qwen2.5-3B-Instruct（Q4_K_M）已实测**：自然对话、通用知识、带引用 RAG、换问法、短拒答、计算器；Ollama/vLLM 与更大模型对比未测 |

之后若继续迭代，权限侧建议顺序：改密/用户管理 → 登录限速与审计日志 → 文档级 ACL/多租户；对话侧：真实模型通用对话评测 → 用真实 embedding/LLM 改写查询 → 真正的 token streaming。

### 10.6 本轮新踩坑

1. **规则互相抵消**：先把“病假是带薪的吗”规范成“带薪病假”，随后旧的别名又把“带薪病假”压成“病假”，丢失限定词，检索反而变差；删掉该别名并把“带薪病假”作为独立词保留，p02 恢复通过。规则顺序与保留限定词很重要。
2. **删除疑问词留下空格**：原本返回“迟到 处理”，两个中文串被空格切开，bigram 无法跨过去；在规范化末尾去掉中文字符之间的空格后恢复。
3. **闲聊路径改变了旧 LLM 测试的预期**：原来测试用“处理这个任务”等非内部问题触发 ReAct，新逻辑把它们识别为一般话题，结果走了 `llm_chat`。测试输入改为含“公司”的内部化问题后恢复——提醒我们测试要覆盖真实路由，而不只是测代码分支。
4. **在读取请求体之前就返回 400/403 会引起连接中断**：服务端 `_error_payload()` 现在会先排空较小的未读请求体（或置 `Connection: close`），让浏览器稳定拿到 JSON 错误而非 `ConnectionAbortedError`。
5. **旧索引向量口径变化**：查询规范化影响哈希向量输入，所以提升 embedding signature 到 `v2`；`ensure_ready()` 自动重建旧索引，不需要用户手工删 `data/index.json`。
6. **浏览器测试不能依赖文档顺序**：员工全文检查一开始点了第一份资料（公司概况），却断言年假正文，必然失败；改为按资料标题找“员工假期与考勤制度”再点，测试更稳健。

### 10.7 第三轮：去“AI 味”与真实本地模型实测

**起因**：用户反馈“总觉得很假、AI 味很重”，并问是不是因为没有建数据库。检查事实：SQLite 用户库、会话库与 JSON 索引都在；真正的问题是**离线回复太像客服模板、拒答太长太整齐、页面文案太像宣传海报，以及当时还没有接真实模型**。第三轮按“先改语气，再接模型”的顺序做。

**第一，离线聊天不再像客服**

- `offline_chat_reply()` 从“你好呀！我是知源，很高兴见到你。今天想随便聊聊，还是查点公司的资料？”改成“来了。今天怎么样？”/“在呢。怎么了？”这类一到两句的短回复。按问题内容稳定选择变体，不带感叹号，不每句都追问。
- 情绪回复按类分支：累、压力/焦虑、失眠、难过/委屈、emo、一般情绪；不再统一输出“听起来你现在真的有点不容易……先喝点水……”的长共情稿。吃饭建议按早餐/午饭/晚饭/夜宵给具体选择；笑话只讲笑话本身，不再硬接一句互动。
- 拒答从“知识库和已启用工具中没有足够依据……建议：1/2/3”缩成两句：“手头的资料里没找到相关内容，我就不乱猜了。你可以换个更具体的说法，或者把相关文件补进来再问我。”
- 新增 `has_service_voice()`：识别短回复里的客服/助手套话，例如“有什么可以帮助你的吗”“很高兴为您服务”“希望对你有所帮助”“作为一个 AI 助手”，以及“好的，我来给你讲个笑话”这类空铺垫；一旦命中，不展示给用户，改用离线自然短句。`polish_chat_reply()` 会去掉“知源：”“好的，我来给你讲个笑话。”这类开头。
- 2 个新测试文件用例覆盖这些细节：`tests/test_conversation.py` 从 7 个增至 10 个，第三轮结束时总测试数 90 → **93**（第四轮后为 99）。

**第二，接真实模型而不是只写配置**

1. **运行时**：使用 `llama.cpp` 的 Windows CPU 版 `llama-server.exe`（b7589，预先编译，来自 hf-mirror 上的公开 Windows 构建包）；它提供 OpenAI 兼容的 `/v1/chat/completions`。没有安装 Ollama，也没有用云端 API 或上传公司语料。
2. **模型**：从 ModelScope 下载 `Qwen2.5-3B-Instruct-GGUF` 的 `qwen2.5-3b-instruct-q4_k_m.gguf`（约 2.0 GB，真实开源权重），CPU 推理，上下文 4096、8 线程。先试了 Qwen2.5-1.5B-Instruct：它能回答“李白是谁”，但“你好”容易冒出“有什么可以帮你的吗”，“讲笑话”常常只有铺垫或不成笑话，RAG 初版提示也不带 `[1]`。所以最终换成 3B，并把 1.5B 的模型权重删掉，避免脚本选错。
3. **配置**：`.env`（不打包、不提交）当前为：

   ```dotenv
   KA_LLM_PROVIDER=openai_compatible
   KA_LLM_MODEL=qwen2.5-3b-instruct
   KA_LLM_BASE_URL=http://127.0.0.1:8080/v1
   KA_LLM_TIMEOUT=180
   ```

   启动方式：`.\scripts\run-local-model.cmd`。脚本在 `scripts/run-local-model.ps1/.cmd`，会在 `local_models/llama.cpp` 找 `llama-server.exe`，加载 `local_models` 中最新的 GGUF。`local_models/`（约 2 GB）与 `.env` 都在 `.gitignore` 中，也不会进 Skill zip；所以别人拿 zip 后要自备模型或配置 Ollama/vLLM/其他兼容服务。
4. **本地标签**：`Settings.llm_endpoint_is_local` 识别 localhost；本机 OpenAI 兼容端点显示为“本地模型 · qwen2.5-3b-instruct”，而不是让人误以为在调用云端。

**第三，针对真实小模型调 Prompt 与路由**

- **通用对话 Prompt** 重写为“在微信上回复同事”，明确禁止客服套话、感叹号、列点和每次反问，并加两段风格示例（谢谢→“没事。”；累死了→“听着就挺累的。先歇会儿吧，别硬撑。”）。
- **RAG Prompt** 给一个严格的引用示例（资料 `[1]` → 回答“…… [1]。”）。1.5B 在旧提示下 RAG 输出没有编号，导致引用校验失败回退；3B + 新示例后实测返回“入职满一年后，每年有 5 天年假 [1]。”并标记 `llm_rag`。
- **纯一般问题提前分流**：`general_llm_fast` 让“李白是谁”这类无内部线索的问题直接走通用对话，不再先硬塞进公司引用校验；内部关键词问题仍走 RAG/拒答。
- **内部线索守卫做细**：新增 `_PERSONAL_ADVICE_RE`，让“老板让我周末加班，我该怎么拒绝？”这类**个人求助/吐槽**走闲聊，不因出现“老板/加班”就当成制度查询；真正的“公司制度怎么规定”仍算内部问题。
- **模型说资料不足后不空转**：真实 3B 在“火星研发中心”上最初被送入 ReAct，连续调了 5 次本地检索，耗时约 95 秒才回答。修改为：模型已判定 `INSUFFICIENT` 且问题不需要计算/时间/联网（无工具 affordance）时，直接短拒答；只有计算、时间或启用的联网/天气才继续工具循环。“年假 5 天+3 天一共多少”仍会进入计算器，原有工具测试用这类提问保留。
- **工具/通用路由测试**：第三轮结束时 93 项全过（第四轮后 99 项）；离线 base 23/23、paraphrase 18/18 不回退。

**真实模型实测结果（`scripts/real_model_smoke.py`，一次本机运行）**

| 问题 | 模式 | 回答（节选） | 耗时 |
| --- | --- | --- | ---: |
| 你好！ | `llm_chat` | 嗨！咋样？ | 0.59 s |
| 今天有点累 | `llm_chat` | 歇会儿，别急着做事。 | 1.27 s |
| 李白是谁？ | `llm_chat` | 李白是唐朝的诗人，写了很多有名的诗。 | 1.45 s |
| 员工入职满一年后，每年有几天年假？ | `llm_rag` | 入职满一年后，每年有 5 天年假 [1]。 | 2.11 s |
| 在北京出差住酒店，一晚最多能报多少钱？ | `llm_rag` | 北京出差住酒店，一晚最多能报 600 元 [1]。 | 2.25 s |
| 公司是否在火星设有研发中心？ | `insufficient` | 手头的资料里没找到相关内容，我就不乱猜了。…… | 0.47 s |
| 请计算 (1280 * 0.85 + 60) / 2 等于多少？ | `llm_agent` | 计算结果是 574 | 11.0 s |

原始 JSON 在 `examples/sample-output/real-model/`（含 `model_info.json`、`real_rag.json`、`real_refusal.json` 等）。模型输出不是确定函数：重跑措辞、耗时都会变；上表是一次真实运行的记录，不是 benchmark。

**边界与诚实结论**

- 真实 3B 已跑通对话、通用知识、RAG（引用校验通过）、拒答和计算工具；这比“只写一个适配器”前进了一大步，但 3B 仍是小模型，复杂建议可能浅或生硬（例如“怎么拒绝周末加班”的建议只算中规中矩），不能把它宣传成 GPT-4 级体验。
- CPU 推理延迟肉眼可见（本次大部分聊天/RAG 约 0.5–2.5 秒，计算器调用模型规划约 11 秒；重跑可能更慢）；要稳定低延迟或更高质量需更大模型、GPU 或 Ollama/vLLM 调优。
- `local_models/` 和 `.env` 不进 zip；嵌入仍是哈希向量，没有换真实 embedding。Ollama/vLLM 真实服务仍没测，只测了 llama.cpp 的 OpenAI 兼容端点。
- 原有契约测试、脚本化 LLM 测试、真实浏览器 E2E 都保留；E2E 用真实 3B 跑通，并重新截图（第三轮结束时 10 张；第四轮后 12 张；result 里记录 `pageErrors=[]`、经理/员工权限和 403）。

### 10.8 第四轮：问题分类、经理/老板升级与资料补充闭环

**触发**：用户指出“员工问知源还不如直接问老板”，并给出方向：对员工的问题分类收集；问的人数和次数多了，就补进对应管理资料；第一次没解决的问题先转经理，经理答不了再转老板；不必要求知源对所有问题都答得完美。这一轮把该方向做成一个最小但完整的闭环。

**数据模型（`data/questions.sqlite3`）**

| 表 | 作用 |
| --- | --- |
| `question_events` | 每次收集到的员工提问：问题、稳定分组键 `normalized`、分类 key/label、提问人、结果（`self_served` / `ticket_created` / `ticket_linked`）、关联工单、时间 |
| `question_tickets` | 需要人回答的工单：问题快照、分类、发起人、状态 `pending_manager → pending_boss → answered`、答复与答复人、升级记录、发布后的资料 `source` |
| `faq_publications` | 已回答工单发布为 FAQ 资料后的索引：`normalized`、标题、来源文件、发布人、时间；用于高频问题显示“已补充资料” |

**分类与分组**

- `questions.classify_question()` 用可审阅的词组规则分 9 类：休假与考勤、差旅与报销、信息安全、入职与培训、薪酬与福利、项目交付、采购与合同、行政与办公、其他；分类是规则，不是模型自动生成的不可解释标签。
- `normalize_question_key()` 复用 `strip_question_filler()` 得到检索焦点，再去掉标点和空白作为工单/频率分组键。例：“年假有几天？”“年假有几天”归为一组；未处理期间同组的新提问并入同一张工单，累计 `ask_count` 和不同 `asker_count`，避免经理收到十条相同待办。
- 默认高频条件是 **次数 ≥ 3 且提问人数 ≥ 2**（`KA_FAQ_HOT_COUNT` / `KA_FAQ_HOT_ASKERS` 可调）。只有次数多但始终同一个员工问，不会直接判成“人多”；两个指标都在看板里展示。

**状态流与权限（服务端强制）**

```
员工提问 → route=insufficient/max_steps → 建单 pending_manager（或并入已有未结工单）
经理/老板看板 → 经理点「回复员工」→ answered（员工在「我的提问」看到答复）
经理点「我也答不了，转给老板」→ pending_boss → 只有 admin 能回复
answered 工单 → 经理/老板点「补充到资料库」→ 生成 FAQ 文档并重建索引
```

| 动作 | 员工 | 经理 | 老板（admin） |
| --- | :---: | :---: | :---: |
| 查看自己的工单/回复（`GET /api/questions/mine`） | 是（仅自己） | 是（作为员工问的） | 是 |
| 查看 `GET /api/questions/dashboard` | **403** | 是 | 是 |
| 回复 `POST /api/questions/{id}/answer` | 否 | 只答 `pending_manager` | 可答 `pending_manager` / `pending_boss` |
| 升级 `POST /api/questions/{id}/escalate` | 否 | 是（只能把 `pending_manager` 转老板） | 否（老板不需要升级） |
| 发布 `POST /api/questions/{id}/publish` | **403** | 仅 `answered` 工单 | 仅 `answered` 工单 |

- 只有 `employee` 的网页提问进入收集和工单；经理/老板自己问的问题不建单，也不会因为测试/日常查询污染员工的待办。闲聊、通用知识走 `chat` 不收集；带内部线索且有答案的 RAG 只记事件、不建单；`insufficient` / `max_steps` 才建单。
- 员工只能看到自己参与的工单（通过 `question_events.asker_id`）；经理/老板看板可以看到所有员工问题、提问者显示名和分类统计。没有推送通知，员工打开侧栏「我的提问」即可看答复/状态。
- 发布 FAQ：`Application.publish_faq()` 调 `build_faq_document()` 生成 Markdown（标题“常见问题：…”，含“员工问题/标准答复/补充说明”，写入提问次数、人数、答复人、时间），经 `KnowledgeBase.add_bytes()` 存为 `knowledge/uploads/faq-<分类key>-<sha1前10位>.md` 并自动 `reindex`；发布前后同一问题再次提问，前者转人工、后者开始能走 RAG 引用（`tests/test_web_questions.py` 实际验证了“导盲犬”答复可通过 FAQ 被引用）。
- 网页聊天结果里附加 `question_category` 与 `question_ticket`；服务端用新加的 `MemoryStore.update_last_assistant_meta()` 把这两个字段写回刚持久化的助手消息 `meta`，所以刷新/重载会话后仍能看到“已转给经理”的提示，而不是只在不刷新时显示。

**界面**

- 侧栏新增「我的提问」（员工）/「问题看板」（经理/老板），见 `ui-my-questions.png` 与 `ui-question-board.png`。
- 员工端统计等待回复/已回复/总提问，卡片展示分类、状态、次数/人数、问题、答复与答复人；待处理时显示“已转给经理，等回复”或“已升级给老板”。
- 管理端看板包含待处理（写答复并回复员工；经理可转老板）、高频问题（达到双阈值，已回复的可“补充到资料库”）、最近回复（显示结果并允许补充资料）、分类统计、最近收集；发布成功后刷新资料统计并提示“已补充到资料库：常见问题…”。
- 员工聊天消息下方显示工单提示条：分类 · 已转给经理 · 如何查看回复；新工单和并入已有工单都显示。

**验证**

- 新增 `tests/test_questions.py`（4 项）：分类 9 类、分组键、工单生命周期/并入/次数人数、经理答/升级/老板答、发布 FAQ 状态与内容。
- 新增 `tests/test_web_questions.py`（2 项）：真实 HTTP 全链路（员工首问→第二员工同问→第三问达高频→经理看板→409 先答→回复→员工我的提问→发布 FAQ→资料列表 3 份→同问 RAG 引用）；以及经理升级→经理不能答→老板答→员工看到。还验证了经理提问不建单、员工看板 403、答题/发布权限。
- 总测试从 93 → **99** 全通过；真实浏览器 E2E 使用真实 Qwen2.5-3B 跑通：员工问“公司允许带宠物上班吗？”→已转经理→员工「我的提问」→经理看板回复→员工「我的提问」看到“目前不允许带宠物上班，导盲犬等工作犬按行政流程单独申请。”；`pageErrors=[]`；截图从 10 张增至 **12 张**（新增 `ui-question-board.png`、`ui-my-questions.png`）。API 测试中的“补充到资料库”走离线抽取路径，不额外耗时；浏览器 E2E 为保持资料 12 份没有发布测试工单，发布链路由 HTTP 测试覆盖。
- 新增两个环境变量：`KA_FAQ_HOT_COUNT=3`、`KA_FAQ_HOT_ASKERS=2`。

**边界**

- 没有站内红点/邮件/即时通讯推送：员工要打开「我的提问」看进展；经理要打开「问题看板」看新问题。这是明确的下一步，而不是假装“实时通知”。
- 高频分组是同组字面规范化，不是语义聚类；“年假怎么算”和“年假能休几天”未必归为同一组，仍可能分开计数。分类也是规则，不是部门级/文档级 ACL。
- 合并只发生在工单尚未答复时；同一问题在已答复但未发布前被再次问，会再建新工单，此时“高频问题”卡片会提示用已答复的工单补充资料。
- FAQ 发布是经理/老板的决定，不自动发布；发布后成为普通知识资料，目前没有“撤回 FAQ”专用流程（可用资料管理的删除+重建，但不会回滚 `faq_publications` 记录，展示上可能仍显示已补充）。生产前应补撤回/版本与审计。
- 没有 SLA、超时提醒、负责人分配（只有一个经理队列和一个老板队列）、优先级、附件图片和移动端推送；这些属于业务流程扩展，不是本轮已完成项。

---

## 11. 术语小抄

| 术语 | 在这个项目里的含义 |
| --- | --- |
| RAG | Retrieval-Augmented Generation；先检索证据，再抽取或生成带依据回答 |
| Chunk / 片段 | 切片后的最小检索单元；有标题路径和来源 |
| BM25 | 基于词频、文档频率、文档长度的经典词法排序 |
| Bigram | 把连续两个汉字当作一个词片；无需分词词典 |
| Embedding / 向量 | 文本映射成数值向量；本项目的 `hashing` 是词片特征哈希，不是语义理解 |
| 余弦相似度 | 两向量夹角的余弦；L2 归一化后等于点积 |
| RRF | Reciprocal Rank Fusion；用排名倒数融合多路检索 |
| Top K | 返回前 K 个结果；本项目默认 5 |
| ReAct | Reasoning + Acting 的循环：判断 → 调工具 → 读观察 → 再判断 |
| Function Calling | 让模型按结构化参数调用工具；本项目的 ReAct JSON 是框架无关的实现 |
| Observation | 工具返回的观察结果，作为下一步输入 |
| Citation | `[n]` 与 `citations` 里的证据对应 |
| Evidence | 全部召回证据；被引用的带 `ref` |
| Trace | 检索、判断、工具、回答的可复盘轨迹 |
| Fallback | 模型不可用或校验失败时回退离线路径，并记 `warnings` |
| NDJSON | 每行一个 JSON；本项目用于 `/api/chat/stream` |
| AST 白名单 | 只允许数字、运算符和少量数学函数，不执行任意 Python |
| 增量索引 | 文件哈希、配置签名变化才重建；不是 ANN 级增量 |
| Query Normalization | 本项目可审阅的同义/口语/数字单位规范化；不是通用语义模型 |
| RBAC | 基于角色的访问控制；本项目 admin / manager / employee 三种角色 |
| PBKDF2 | 基于口令的密钥派生；本项目用随机盐 + HMAC-SHA256 存密码哈希 |
| HttpOnly Cookie | JavaScript 读不到的登录 Cookie；本项目加 SameSite=Lax，仅本地 HTTP |
| IDF | 逆文档频率；越少见的词权重越高。本轮用它改进抽取式句子选择 |

## 12. 延伸阅读（外部资料）

- [Python 标准库文档](https://docs.python.org/3/library/)：`zipfile`、`xml.etree.ElementTree`、`sqlite3`、`http.server`、`unittest`。
- [BM25 原论文与检索入门](https://en.wikipedia.org/wiki/Okapi_BM25)。
- [Reciprocal Rank Fusion 原始论文](https://plg.uwaterloo.ca/~gvcormac/cormacksigir09-rrf.pdf)。
- [ReAct: Synergizing Reasoning and Acting in Language Models](https://arxiv.org/abs/2210.03629)。
- [Ollama API 文档](https://github.com/ollama/ollama/blob/main/docs/api.md)。
- [vLLM OpenAI 兼容服务器](https://docs.vllm.ai/en/latest/serving/openai_compatible_server.html)。
- [FAISS 文档](https://faiss.ai/)。
- [LangGraph 文档](https://langchain-ai.github.io/langgraph/)。
- [FastAPI 文档](https://fastapi.tiangolo.com/) 与 [Gradio 文档](https://www.gradio.app/docs)。
- [OWASP Password Storage Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html) 与 [Session Management Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html)：密码哈希与 Cookie 会话的进一步阅读。

> 最后提醒：本项目是一个毕业设计起点和完整示例，不是法律、人事或财务建议。真正上线前要补权限、审计、并发与模型/向量服务的真实质量评估。
