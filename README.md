# 知源 Knowledge Ark

## 项目介绍

**把散落的资料，变成有出处的答案；也能像同事一样，和你正常聊两句。**

知源是一个本地优先、零强制第三方依赖的开源 **Agent + RAG 企业知识助手**，同时也是一个可复用的 Agent Skill（入口：[SKILL.md](SKILL.md)）。它把企业内部制度、产品资料和项目文档做成可检索的知识库，让回答带着原文引用出现；对日常寒暄、心情、笑话、午饭建议这类话题，则自然回应，不再用“知识库没有依据”拒答。

网页端有本地登录与角色：**员工**可以对话、查制度、查看资料全文、跟进自己的提问；**老板 / 经理**还可以上传、删除资料、重建索引、处理员工问题并补充 FAQ。权限由服务端强制校验，不只是隐藏按钮。

> 本项目是**可本地运行的参考实现**，不是公网身份系统或企业正式制度文件。当前工作区已用 **llama.cpp + Qwen2.5-3B-Instruct（Q4_K_M）** 真实跑通，`.env` 指向本机 `http://127.0.0.1:8080/v1`；示例公司“星禾科技”和全部制度均为虚构演示数据。

### 实际使用的技术栈

| 层 | 技术 | 说明 |
| --- | --- | --- |
| 语言 | Python 3.10+ | 核心只用标准库；当前工作区已验证 `.venv` |
| 文档解析 | 标准库 + 可选 `pypdf` | Markdown、TXT、CSV/TSV、JSON、HTML、DOCX、XLSX、PPTX、PDF |
| 检索 | 自实现 BM25 + 哈希向量 + RRF | 中文按字符 bigram；默认向量不是语义 embedding；含同义词/口语/数字规范化 |
| 生成模型 | llama.cpp + Qwen2.5-3B-Instruct（Q4_K_M，CPU） | 当前真实模型；也支持 Ollama、OpenAI 兼容 HTTP 适配器 |
| 对话与 Agent | 显式状态机 + 有界 ReAct | 日常对话、带引用 RAG、工具调用、回退与轨迹；未使用 LangChain |
| 存储 | SQLite + JSON | 账号/登录 `data/auth.sqlite3`、会话 `data/memory.sqlite3`、问题工单 `data/questions.sqlite3`、索引 `data/index.json` |
| 服务与前端 | `http.server.ThreadingHTTPServer` + 原生 HTML/CSS/JS | 本地 HTTP API、NDJSON 流式界面；无 FastAPI/Gradio/前端构建步骤 |
| 安全 | PBKDF2-HMAC-SHA256 + HttpOnly Cookie | 密码加盐哈希；老板/经理/员工角色；服务端 401/403；会话 owner 隔离 |
| 验证 | 标准库 `unittest` + 无头 Edge DevTools Protocol | 99 项测试、离线评测、真实模型实测、UI 冒烟 |

## 它能解决什么问题

知源不是要“替老板做决定”，而是先接住**重复、以资料为依据、可以直接查答案**的问题：

- **制度、流程不知道去哪查**：员工不用翻很多文件，直接问“年假有几天”“出差住宿上限多少”，回答会给出原文引用。
- **同一个问题反复问老板/ HR**：常见问题由知源先答；资料里没写的问题先分类记录、转给经理，经理再答不了升级给老板，不必要求知源什么都答得完美。
- **答案不知道能不能信**：每条事实句要求带 `[1]` 这样的引用，证据面板展示原文、章节和来源；内部资料证据不足时简短拒答，不硬猜。
- **换个问法就答不上**：内置可解释的同义短语、口语规则和中文数字单位规范化，例如“带薪年休假” ↔ “年假”、“住酒店一晚最多能报多少钱” ↔ “住宿费上限”、“一年” ↔ “1 年”。
- **员工只被允许看，不能乱改**：员工可看资料全文和自己的提问；上传、删除、重建索引以及问题看板只允许老板/经理操作。
- **反复被问的问题没人整理**：问题看板按 9 类统计提问次数和人数；同一问题达到阈值时提示“高频问题”，经理/老板可把答复补充为对应分类的 FAQ 资料，之后能被 RAG 引用。
- **想复盘回答过程**：每次回答都有 `route / answer_mode / citations / evidence / trace / warnings`；命令行、网页和导出 JSON 都能检查。

**它不解决什么：** 不能替代经理/老板做审批、例外判断或责任承担；不能保证任意开放话题都答得好；没有 OCR、实时天气/搜索默认未启用、没有真实语义 embedding；本地演示账号也不适合直接暴露到公网。详细边界见文末和 [验收报告](docs/ACCEPTANCE_REPORT.md)。

![知源首页：登录后的欢迎页、问题卡片与本地知识库状态](docs/screenshots/ui-home.png)

## 主要功能与特性

- **自然对话**：问候、感谢、道别、自我介绍、情绪倾诉、鼓励、笑话、吃喝与周末建议走独立对话路径。真实模型负责开放话题、情绪陪伴和通用知识；离线短句已去掉“很高兴为您服务”的客服腔，不每句追问、不说教；模型若冒出客服套话，会自动换成更自然的短回复。
- **换一种问法也能答**：内置同义词/口语改写与中文数字单位规范化；规则覆盖典型问法，**不是通用语义理解**。
- **角色权限**：员工只读；老板/经理可管理资料、查看问题看板、回复/升级员工问题、发布 FAQ；会话按用户隔离。
- **问题分类与人工升级闭环**：员工网页上问不到的内部问题会按 9 类记录、统计次数和人数并转给经理；经理答不了可升级给老板；同一问题达到 `KA_FAQ_HOT_COUNT` 次且来自 `KA_FAQ_HOT_ASKERS` 位同事时，问题看板标记为高频，可把答复一键补充为 `knowledge/uploads/faq-*.md`，之后由 RAG 引用回答。当前默认阈值为 3 次 / 2 人，可配置。
- **多格式入库**：Markdown、TXT、CSV/TSV、JSON、HTML、DOCX、XLSX、PPTX、PDF（PDF 需可选依赖 `pypdf`）。
- **混合检索**：标题感知切片 + 字符重叠；BM25 与哈希向量各自排序，再用 RRF 融合。
- **可核验回答**：真实模型生成的事实句也必须带 `[1]` 引用并通过本地编号校验；证据面板展示原文、章节、来源和双路分数；内部资料证据不足时简短拒答。
- **Agent 工具循环**：本地知识库检索、文档阅读、当前时间、安全计算器；可选 SearXNG 联网检索和天气查询。过程有界、可回退、可追踪。
- **本地记忆与页面**：SQLite 会话记忆、追问补全、会话按登录用户隔离；流式 WebUI 含登录、资料上传/删除/全文阅读、问题看板与「我的提问」。
- **可复现评测**：23 道基础回归题 + 18 道换问法题（含 2 道拒答题），另有 99 项自动测试；真实模型回答保存在 `examples/sample-output/real-model/`。

![真实模型生成的带引用回答和证据面板](docs/screenshots/ui-answer.png)

![经理的问题看板：待处理工单、分类统计和最近收集](docs/screenshots/ui-question-board.png)

## 安装方法（快速开始）

### 方式一：直接启动当前工作区（推荐给第一次使用）

当前工作区已经准备好 `.venv`、本机模型 `local_models/`（约 2 GB）和指向本地模型的 `.env`。

1. 在文件资源管理器打开项目根目录 `D:\Agent Personal AI Assistant`。
2. **双击 `scripts\start-all.cmd`**；或者在 PyCharm 底部 Terminal 输入：
   ```powershell
   .\scripts\start-all.cmd
   ```
3. 脚本会检查模型（8080）和网页（8765）是否在运行；未运行时会在**两个新弹出的黑窗口**分别启动本地模型和知源网页，等待就绪后自动打开浏览器。
4. 在浏览器打开 `http://127.0.0.1:8765`，在登录页点击演示账号自动填入，或手动输入账号密码。
5. **两个黑窗口不要关**，关闭即停止服务；要停止时分别关掉它们或在窗口里按 `Ctrl+C`。如果两个服务本来就在运行，脚本只会打开浏览器。

![登录知源：账号密码与三个演示账号](docs/screenshots/ui-login.png)

### 方式二：手动分别启动（效果相同）

在终端 1 启动本地模型（保持窗口不关）：

```powershell
.\scripts\run-local-model.cmd
```

在终端 2 启动网页（保持窗口不关）：

```powershell
.\scripts\run.cmd serve
```

然后浏览器打开 `http://127.0.0.1:8765`。

### 方式三：从 zip 或一台新电脑开始

1. 安装 **Python 3.10 或更高版本**，解压项目并进入项目根目录。
2. 核心功能**不需要安装第三方包**。只有解析 PDF 时才需要可选依赖：
   ```powershell
   .\.venv\Scripts\python.exe -m pip install -r requirements-optional.txt
   ```
   如果还没有 `.venv`，可先用 `python -m venv .venv` 创建；不建虚拟环境、直接用系统 Python 3.10+ 也可以。
3. 没有 `.env` 时默认使用 **离线 `extractive` 模式（不调用大模型）**，仍然可以查资料、看引用、聊天、登录和管理问题。想显式配置离线模式，把 `.env.example` 复制为 `.env` 即可（其中默认 `KA_LLM_PROVIDER=extractive`）。
4. 建索引并启动网页：
   ```powershell
   .\scripts\run.cmd reindex --force
   .\scripts\run.cmd serve
   ```
5. 想用真实模型，按下一节配置 Ollama、OpenAI 兼容服务或本机 llama.cpp。`start-all.cmd` 只有在项目里已有 `local_models/` 和 `.env` 时才一键启动模型；**zip 不包含模型权重、`.env` 和本机已有 `.env` 设置**。

### 接入真实模型（可选）

当前工作区的 `.env` 是：

```dotenv
KA_LLM_PROVIDER=openai_compatible
KA_LLM_MODEL=qwen2.5-3b-instruct
KA_LLM_BASE_URL=http://127.0.0.1:8080/v1
KA_LLM_TIMEOUT=180
```

对应 `scripts\run-local-model.cmd` 会加载 `local_models/llama.cpp/llama-server.exe` 和 `local_models/qwen2.5-3b-instruct-q4_k_m.gguf`（真实 Qwen2.5-3B-Instruct，llama.cpp b7589，CPU，上下文 4096）。**模型文件约 2 GB，不入 zip**；本机建议留 4 GB 以上可用内存。

也可以复制 `.env.example` 为 `.env` 后改成 Ollama 或 OpenAI 兼容服务：

```dotenv
# Ollama
KA_LLM_PROVIDER=ollama
KA_LLM_MODEL=qwen2.5:7b
KA_LLM_BASE_URL=http://127.0.0.1:11434

# 或 vLLM / OpenAI 兼容服务
KA_LLM_PROVIDER=openai_compatible
KA_LLM_MODEL=Qwen/Qwen2.5-7B-Instruct
KA_LLM_BASE_URL=http://127.0.0.1:8000/v1
KA_LLM_API_KEY=
```

向量默认仍为离线哈希基线（不是语义 embedding）；切换 `KA_EMBEDDING_PROVIDER` 后需运行 `.\scripts\run.cmd reindex --force`。模型端点不可用或真实回答没有通过引用校验时，会带 `warnings` 回退离线路径，不会伪装成功。更完整的配置键见 [.env.example](.env.example)。

### Linux / macOS

```bash
sh scripts/run.sh reindex
sh scripts/run.sh serve
```

`run-local-model.cmd` 和 `start-all.cmd` 是 Windows 启动脚本；其他平台按 `.env.example` 配置 Ollama / OpenAI 兼容服务，或只使用离线模式。

## 登录与权限

首次启动网页（`data/auth.sqlite3` 中没有用户时）会写入三个本地演示账号；登录页可以点击演示账号自动填入：

| 账号 | 默认密码 | 角色 | 能做什么 |
| --- | --- | --- | --- |
| `admin` | `admin123` | 老板 | 对话、查看资料全文、上传/删除资料、重建索引、查看问题看板、回复员工、处理升级问题、补充 FAQ 资料 |
| `manager` | `manager123` | 经理 | 同老板：可管理资料、查看问题看板、回复员工；答不了可以把问题转给老板 |
| `employee` | `employee123` | 员工 | 对话、查看全部资料全文、管理自己的会话、在「我的提问」跟进自己的问题；**不能**上传、删除、重建索引或查看别人的问题 |

- 服务端接口强制校验：未登录访问业务接口返回 401；员工调用管理或问题看板接口返回 403；员工与经理的会话互相不可见、不可继续。员工从资料库中看得到全文，但看不到管理按钮。
- 密码以加盐 PBKDF2-HMAC-SHA256 保存；登录会话是随机 token 的 `HttpOnly; SameSite=Lax` Cookie，数据库只存 token 哈希。
- 演示密码可在 `.env` 中用 `KA_DEMO_ADMIN_PASSWORD` / `KA_DEMO_MANAGER_PASSWORD` / `KA_DEMO_EMPLOYEE_PASSWORD` 改掉；**仅在用户表为空时写入**，之后改 `.env` 不会重置已有账号。替换密码后登录页不再明文显示演示密码。
- `KA_AUTH_ENABLED=false` 可显式切回本地信任模式（仅用于可信环境或自动化测试）。命令行 `ask` / `reindex` 不经过网页登录。

## 使用方法

### 网页端

1. 登录后点 **「新建对话」**，直接输入问题，或点首页的问题卡片。
2. 回答出现后，点正文中的 `[1]` 可看证据卡片；右侧「证据与轨迹」可以查看原文、章节、来源、检索分数和执行轨迹。
3. 经理/老板点侧栏 **「管理资料」**：可以把 Markdown/Word/PDF 等拖进上传区、删除资料（需确认）、点“重新索引”；点任意资料的“阅读全文”可看全部片段。员工点 **「查看资料」** 只有只读资料库和“阅读全文”，没有上传/删除/重建按钮。
4. 员工在资料里问不到答案时，输入 **「我的提问」** 查看问题状态和经理/老板回复；经理/老板在 **「问题看板」** 回复员工、把答不了的问题转给老板，或把已回复的高频问题补充到资料库。
5. 对话可以新建、切换、删除；会话按登录用户隔离；手机宽度（如 390px）下会自动切换为抽屉式侧栏。

![经理资料管理：上传区、重新索引与资料列表](docs/screenshots/ui-library.png)

![员工只读资料库：没有上传、删除和重新索引按钮](docs/screenshots/ui-employee-library.png)

![阅读资料全文：按片段显示原文与章节](docs/screenshots/ui-document.png)

![员工阅读全文](docs/screenshots/ui-employee-document.png)

![员工「我的提问」：看到经理的完整回复和答复人](docs/screenshots/ui-my-questions.png)

![390px 宽度移动端](docs/screenshots/ui-mobile.png)

### 命令行

在项目根目录运行（`run.cmd` 会自动找 `.venv` 或系统 Python）：

| 目的 | 命令 |
| --- | --- |
| 重建索引 | `.\scripts\run.cmd reindex --force` |
| 导入一份资料到 `knowledge/uploads/` | `.\scripts\run.cmd add .\my-policy.md` |
| 带引用提问 | `.\scripts\run.cmd ask "员工入职满一年后，每年有几天年假？"` |
| 完整 JSON 回答 | 在 `ask` 后加 `--json`，例如 `.\scripts\run.cmd ask --json "问题"` |
| 正常聊天 | `.\scripts\run.cmd ask "你好！"`、`"讲个笑话吧"`、`"我今天有点累"` |
| 换一种问法提问 | `.\scripts\run.cmd ask "在北京出差住酒店，一晚最多能报多少钱？"` |
| 多轮追问 | `.\scripts\run.cmd ask "那病假呢？" --session study-1`（同一会话 ID） |
| 只看检索 | `.\scripts\run.cmd search "年假 天数" --top-k 5` |
| 运行基础评测 | `.\scripts\run.cmd eval` |
| 运行换问法评测 | `.\scripts\run.cmd eval --cases examples\eval\paraphrase_cases.jsonl --out examples\sample-output\paraphrase_report.json` |
| 环境自检 | `.\scripts\run.cmd doctor` |
| 启动真实本地模型 | `.\scripts\run-local-model.cmd`（默认 8080；当前 `.env` 已指向它） |
| 本地网页 | `.\scripts\run.cmd serve` → `http://127.0.0.1:8765` |

也可以不经 `run.cmd`，直接用 Python 运行：

```powershell
.\.venv\Scripts\python.exe -m knowledge_ark ask "员工入职满一年后，每年有几天年假？"
.\.venv\Scripts\python.exe -m knowledge_ark ask --json "问题"
.\.venv\Scripts\python.exe -m knowledge_ark serve
```

**问题闭环怎么试：**用员工账号登录，问一个资料里没有的内部问题（例如“公司允许带宠物上班吗？”）→ 看消息下方的“已转给经理”和侧栏「我的提问」；再用经理账号登录 → 打开「问题看板」→ 填写答复并点击“回复员工”（或转给老板）；同一问题被不同员工多次问到后会出现在“高频问题”里，回复后可以点“补充到资料库”。员工再次提问，会从新 FAQ 里引用回答。当前只收集**员工的网页内部提问**；经理/老板自己的提问、闲聊和通用知识不建工单。没有推送通知，员工打开「我的提问」看进展。

## 输入输出示例

以下**真实模型输出**来自本机 `llama.cpp llama-server` 加载 Qwen2.5-3B-Instruct（Q4_K_M）后的一次实测；完整 JSON、耗时与更多样例在 `examples/sample-output/real-model/`。模型有随机性，重跑措辞和耗时可能不同。

### 1. 制度问答（真实模型，`llm_rag`，带引用）

```text
> 员工入职满一年后，每年有几天年假？
入职满一年后，每年有 5 天年假 [1]。
```

### 2. 换一种问法（真实模型，`llm_rag`）

```text
> 在北京出差住酒店，一晚最多能报多少钱？
北京出差住酒店，一晚最多能报 600 元 [1]。
```

### 3. 普通聊天（真实模型，`llm_chat`）

```text
> 你好！
嗨！咋样？

> 今天有点累
歇会儿，别急着做事。

> 李白是谁？
李白是唐朝的诗人，写了很多有名的诗。
```

![真实模型日常对话：回答、意图识别与证据面板](docs/screenshots/ui-chat.png)

固定的小请求不勉强小模型现编：“讲个笑话”会从本地短笑话库里挑一个；“你好”如果模型冒出“有什么可以帮助你的吗”，会自动换成更像同事的短句。**离线模式（不启动模型）**也保持同样的克制语气：

```text
> 你好！
来了。今天怎么样？

> 我今天有点累，心情不好
听着就挺累的。先把手头的事放一放，缓口气再说。

> 讲个笑话吧
冰箱问我怎么又打开了。我说在找灵感，它说那你先把门关上。
```

### 4. 工具调用与边界（真实模型）

```text
> 请计算 (1280 * 0.85 + 60) / 2 等于多少？
计算结果是 574

> 公司是否在火星设有研发中心？
手头的资料里没找到相关内容，我就不乱猜了。你可以换个更具体的说法，或者把相关文件补进来再问我。
```

![真实模型调用安全计算器及执行轨迹](docs/screenshots/ui-tool.png)

### 5. 问题分类与转交（网页端）

员工在网页问“公司允许带宠物上班吗？”：

```text
回答：手头的资料里没找到相关内容，我就不乱猜了。……
消息下方提示：行政与办公 · 资料里没找到，已转给经理。回复会出现在左侧「我的提问」里。
```

经理在「问题看板」回复“目前不允许带宠物上班，导盲犬等工作犬按行政流程单独申请。”后，员工在「我的提问」看到：

```text
已回复
公司允许带宠物上班吗？
目前不允许带宠物上班，导盲犬等工作犬按行政流程单独申请。
— 李经理（经理）
```

### 6. `ask --json` 核心字段（真实模型节选）

```json
{
  "answer": "入职满一年后，每年有 5 天年假 [1]。",
  "answer_mode": "llm_rag",
  "route": "rag",
  "citations": [
    {
      "ref": 1,
      "chunk_id": "chk_…",
      "title": "员工假期与考勤制度",
      "heading": "员工假期与考勤制度 > 年假",
      "source": "02-leave-and-attendance.md"
    }
  ],
  "trace": [
    {"kind": "retrieve", "label": "混合检索"},
    {"kind": "answer", "label": "生成式 RAG 作答"}
  ],
  "session_id": null
}
```

- `answer_mode=offline_chat` / `llm_chat`、`route=chat` 表示日常对话，`citations=[]` 正常；证据面板显示“这是一次日常对话”。
- 有内部证据时走 `llm_rag` 并通过本地引用校验；模型说资料不足且问题不需要计算/时间/联网时，直接短拒答，不反复检索。
- 离线没有 `.env` 模型配置时仍为 `extractive_rag` / `extractive_agent` / `offline_chat` / `insufficient`；真实模型失败会带 `warnings` 回退。
- 网页端员工问题结果还可能带 `question_category`（9 类之一）和 `question_ticket`（`pending_manager` / `pending_boss` / `answered`、次数、人数、答复等）；这些也会写回会话消息的 meta。

## 项目结构

```text
SKILL.md                 Agent Skill 入口（说明 + 工作流 + 输出约定）
README.md                本文件
knowledge_ark/           可运行包
  query_normalize.py      同义词、口语化问法与中文数字单位规范化
  conversation.py         日常对话意图识别、通用/内部问题区分、离线短句、客服腔过滤
  auth.py                 本地用户、密码哈希、登录会话、角色判断
  questions.py            问题分类、提问事件、经理/老板工单、高频聚合与 FAQ 发布
  loaders.py chunking.py  多格式解析、标题感知切片
  retrieval.py            BM25、向量余弦、RRF、证据覆盖判定
  agent.py                RAG 优先 + 日常对话 + 有界 ReAct 工具循环
  providers.py            离线向量、Ollama / OpenAI 兼容适配器
  tools.py                工具注册表、安全计算器、可选网络工具
  memory.py               SQLite 会话记忆（按用户隔离）
  knowledge.py            索引构建与资料管理
  web/                    HTTP API（登录/权限/资料全文/问题闭环）+ 流式 WebUI
knowledge/               12 份虚构演示资料（8 份 Markdown + DOCX/XLSX/PPTX/PDF）
  uploads/               本机上传与由问题补充生成的 FAQ；不入 zip、不提交
examples/eval/           基础评测集 + 换问法评测集
examples/sample-output/  离线样例 + real-model/ 真实模型输出 + 评测报告
tests/                   标准库 unittest 测试（99 项）
scripts/                 run*.cmd / start-all.cmd / 打包 / 示例格式生成 / UI 冒烟 / 本地模型启动 / 真实模型冒烟
docs/                    LEARNING_GUIDE.md、ACCEPTANCE_REPORT.md、12 张真实界面截图
local_models/            仅本机：llama.cpp 运行库 + Qwen2.5-3B-Instruct GGUF（约 2 GB，不入 zip）
data/                    仅本机运行数据：索引、账号、会话、问题工单（不入 zip）
```

## 与图片设想的对应关系

| 图片中的设想 | 当前已运行 | 升级方向 |
| --- | --- | --- |
| Ollama / vLLM / Qwen 本地或云端推理 | 已实现 Ollama `/api/chat`、OpenAI 兼容 `/v1/chat/completions` 适配器；当前用 llama.cpp 实跑 Qwen2.5-3B-Instruct（Q4_K_M，CPU），真实完成 RAG、通用对话、拒答与工具调用 | 改用 Ollama 或 vLLM + 更大模型（7B+）做对比实验；当前 3B 的复杂建议可能不够周全 |
| LangChain Agent 生态、工具调用、记忆 | 用标准库显式实现 Prompt、工具注册表、有界 ReAct 循环、引用校验、对话路由与 SQLite 记忆；未声称使用 LangChain | 用 LangGraph / LangChain 重写编排层，与本实现做对照 |
| FAISS / Chroma / Milvus / Pinecone + 多格式切片 | 已实现多格式切片、精确余弦向量索引、BM25 混合检索与可解释的查询规范化；未安装向量数据库 | 将向量部分替换为 FAISS 等后端，加入 ANN 与量化对比 |
| FastAPI + Gradio 前后端、流式 WebUI | 已实现标准库 HTTP API、NDJSON 流式输出与网页 UI，含登录、角色权限、资料阅读、上传、索引、会话、问题看板和轨迹 | 保持路由契约不变，迁移到 FastAPI + Gradio 或独立前端 |
| 时间、联网、代码、天气、自定义工具 | 已实现时间、AST 白名单计算器、知识库检索/阅读；联网检索与天气默认关闭，可选启用 | 接入真实搜索与天气服务；如需 Python 执行，放到独立容器并加资源限制 |

更完整的技术栈、架构图、每阶段工作流、本轮问题闭环设计、学习路线和答辩速查见 [阶段学习指南](docs/LEARNING_GUIDE.md)；测试、评测与验收证据见 [验收报告](docs/ACCEPTANCE_REPORT.md)。

## 测试与评测

```powershell
.\scripts\run.cmd eval
.\scripts\run.cmd eval --cases examples\eval\paraphrase_cases.jsonl --out examples\sample-output\paraphrase_report.json
.\scripts\run.cmd eval --json --out examples\sample-output\eval_report.json
.\.venv\Scripts\python.exe -m unittest discover -s tests -t . -v
```

- 自动测试：**99 / 99** 通过。包含登录/权限/会话隔离、聊天语气/路由、RAG、工具、上传/删除/重建、问题分类/工单/升级/发布 FAQ、打包和解压独立运行。
- `run.cmd eval` 强制使用离线抽取设置，因此即使 `.env` 接了真实模型也不会等待 41 次生成；真实模型用 `.\scripts\real_model_smoke.py` 单独验证。
- 基础评测：**23 / 23** 通过（20 道有答案 + 3 道拒答）。
- 换问法评测：**18 / 18** 通过（16 道有答案 + 2 道拒答）。
- 评测是演示语料上的**离线抽取回归**，不代表真实模型质量；真实模型小规模输出见 `examples/sample-output/real-model/`，不代表全面 benchmark。

## 已知边界（请先看）

- **模型**：当前是真实的本地 Qwen2.5-3B-Instruct，不是模板；但 3B 仍是小模型，复杂建议、开放话题深度有限，CPU 回复常见 0.5–3 秒、计算题约 11 秒；Ollama/vLLM/7B+ 未实测。模型文件不随 zip。
- **检索**：默认向量仍是哈希 baseline，没有真实语义 embedding；换问法成功来自可审阅的规则层，任意改写仍可能失败；没有 FAISS/Chroma 等 ANN 数据库。
- **问题闭环**：只收集员工网页内部提问，没有推送通知（员工看「我的提问」、经理看「问题看板」）；高频分组按字面规范化，不是语义聚类；FAQ 发布是手动决定。删除已发布 FAQ 后看板的“已补充资料”不会自动回滚，需后续补撤回/版本流程。
- **安全与部署**：本地演示账号体系（PBKDF2、HttpOnly Cookie、401/403、owner 隔离）不等于公网身份系统；没有用户管理界面、改密/找回、登录限速、CSRF token、审计日志、多租户/文档级 ACL；默认只监听 `127.0.0.1`，不要直接暴露公网。
- **没做的**：扫描 PDF/OCR、任意 Python 代码执行、真实联网搜索/天气默认未启用、Git 初始化/提交/推送均未做。示例公司“星禾科技”和制度均为虚构演示数据。

## 许可证与数据声明

代码以 [MIT License](LICENSE) 开源。`knowledge/` 中“星禾科技”及全部制度、人员、电话和邮箱均为虚构演示数据，不代表任何真实企业；请勿将其作为法律、财务或人事依据。
