/* 知源 Knowledge Ark — local, dependency-free single-page UI. */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const icon = (name) => `<svg class="icon" aria-hidden="true"><use href="#i-${name}"></use></svg>`;

  const state = {
    bootstrap: null,
    documents: [],
    sessions: [],
    activeSessionId: null,
    messages: [],
    activeResult: null,
    streaming: false,
    streamAbort: null,
    pendingRef: null,
    inspectorOpen: true,
    uploading: false,
    reindexing: false,
    docsBusy: false,
    readingDocumentId: null,
    questions: null,
    questionsLoading: false,
    modalReturnFocus: null,
    toastTimer: null,
  };

  // --------------------------------------------------------------- utilities

  function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, (char) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }[char]));
  }

  function storageGet(key) {
    try { return window.localStorage.getItem(key); } catch (_) { return null; }
  }
  function storageSet(key, value) {
    try { window.localStorage.setItem(key, value); } catch (_) { /* ignore */ }
  }
  function storageRemove(key) {
    try { window.localStorage.removeItem(key); } catch (_) { /* ignore */ }
  }

  function pad(value) {
    return String(value).padStart(2, "0");
  }

  function formatNumber(value) {
    const number = Number(value);
    return Number.isFinite(number) ? new Intl.NumberFormat("zh-CN").format(number) : "–";
  }

  function formatDate(iso) {
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return "–";
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
  }

  function relativeTime(iso) {
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return "–";
    const diffMs = Date.now() - date.getTime();
    const minutes = Math.max(0, Math.floor(diffMs / 60000));
    if (minutes < 1) return "刚刚";
    if (minutes < 60) return `${minutes} 分钟前`;
    const hours = Math.floor(minutes / 60);
    if (hours < 24) return `${hours} 小时前`;
    const days = Math.floor(hours / 24);
    if (days < 7) return `${days} 天前`;
    return `${date.getMonth() + 1} 月 ${date.getDate()} 日`;
  }

  function formatMs(ms) {
    const value = Number(ms);
    if (!Number.isFinite(value)) return "–";
    if (value < 1000) return `${Math.round(value)} ms`;
    return `${(value / 1000).toFixed(2)} s`;
  }

  function safeUrl(value) {
    try {
      const url = new URL(String(value), window.location.origin);
      if (url.protocol === "http:" || url.protocol === "https:") return url.href;
    } catch (_) { /* fall through */ }
    return null;
  }

  function showToast(message, kind = "info", duration = 3200) {
    const node = $("toast");
    if (!node) return;
    window.clearTimeout(state.toastTimer);
    node.textContent = String(message);
    node.classList.toggle("error", kind === "error");
    node.classList.add("show");
    state.toastTimer = window.setTimeout(() => node.classList.remove("show"), duration);
  }

  async function api(path, options = {}) {
    const method = options.method || "GET";
    const headers = { ...(options.headers || {}) };
    const init = { method, headers };
    if (options.body !== undefined) {
      if (options.raw) {
        init.body = options.body;
      } else {
        headers["Content-Type"] = "application/json";
        init.body = JSON.stringify(options.body);
      }
    }
    let response;
    try {
      response = await fetch(path, init);
    } catch (_) {
      throw new Error("无法连接本地服务，请确认知源仍在运行。");
    }
    let payload = null;
    try { payload = await response.json(); } catch (_) { payload = null; }
    if (!response.ok) {
      const error = new Error((payload && payload.error) || `请求失败（${response.status}）`);
      error.status = response.status;
      throw error;
    }
    return payload;
  }

  async function copyText(text, okMessage = "已复制到剪贴板") {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
      } else {
        const area = document.createElement("textarea");
        area.value = text;
        area.style.position = "fixed";
        area.style.opacity = "0";
        document.body.appendChild(area);
        area.select();
        document.execCommand("copy");
        area.remove();
      }
      showToast(okMessage);
    } catch (_) {
      showToast("复制失败，请手动选择文本。", "error");
    }
  }

  function scrollToBottom(smooth = false) {
    const scroller = $("chatScroll");
    if (!scroller) return;
    const go = () => scroller.scrollTo({ top: scroller.scrollHeight, behavior: smooth ? "smooth" : "auto" });
    if (smooth) window.requestAnimationFrame(go); else go();
  }

  function autoGrow() {
    const input = $("questionInput");
    if (!input) return;
    input.style.height = "auto";
    input.style.height = `${Math.min(input.scrollHeight, 156)}px`;
  }

  // -------------------------------------------------------------- mode + stats

  function isManager() {
    return Boolean(
      state.bootstrap
      && state.bootstrap.permissions
      && state.bootstrap.permissions.manage_documents,
    );
  }

  function renderPermissions() {
    if (!state.bootstrap) return;
    const user = state.bootstrap.user || { display_name: "用户", role_label: "访客" };
    const canManage = isManager();
    $("userName").textContent = user.display_name || user.username || "用户";
    $("userRole").textContent = user.role_label || "访客";
    $("userAvatar").textContent = String(user.display_name || user.username || "用").slice(0, 1);
    $("userChip").title = `${user.display_name || user.username} · ${user.role_label || ""}`;
    $("openDocsBtn").textContent = canManage ? "管理资料" : "查看资料";
    $("reindexBtn").hidden = !canManage;
    $("reindexBtn").parentElement.style.gridTemplateColumns = canManage ? "" : "1fr";
    $("uploadZone").hidden = !canManage;
    $("modalReindexBtn").hidden = !canManage;
    $("docsReadOnlyNote").hidden = canManage;
    $("docsTitle").textContent = canManage ? "管理知识库" : "资料库";
    $("docsSubtitle").textContent = canManage
      ? "上传、查看或移除资料。每次变动都会重新建立本地索引。"
      : "查看知识库中的全部资料。员工为只读权限，上传和管理仅限老板或经理。";
    $("questionsBtnLabel").textContent = canManage ? "问题看板" : "我的提问";
    $("questionsBtnSub").textContent = canManage
      ? "分类 · 转交 · 高频补充资料"
      : "问题进展与经理回复";
    $("logoutBtn").hidden = !(state.bootstrap.auth && state.bootstrap.auth.enabled);
  }

  function renderMode() {
    if (!state.bootstrap) return;
    const app = state.bootstrap.app;
    const config = state.bootstrap.config;
    $("modeLabel").textContent = app.mode_label;
    $("modeBadge").textContent = app.mode_badge;
    $("modeLabel").title = `生成：${app.mode_label} · 向量：${app.embedding_label}`;
    $("composerMode").textContent = config.llm_provider === "extractive"
      ? "离线模式 · 知识问答 + 日常对话"
      : `${config.llm_label} · RAG + 日常对话 + 工具`;
    $("versionText").textContent = `v${app.version}`;
    $("aboutVersion").textContent = `v${app.version}`;
    $("aboutMode").textContent = config.llm_label;
    $("aboutEmbedding").textContent = config.embedding;
    $("aboutTools").textContent = (state.bootstrap.tools || []).map((tool) => tool.title).join("、") || "未启用";
    $("aboutDocsDir").textContent = config.docs_dir;
    $("uploadLimit").textContent = `${config.max_upload_mb} MB`;
  }

  function renderStats() {
    if (!state.bootstrap) return;
    const stats = state.stats || state.bootstrap.stats;
    const config = state.bootstrap.config;
    $("docCount").textContent = formatNumber(stats.documents);
    $("chunkCount").textContent = formatNumber(stats.chunks);
    const warn = Boolean(stats.needs_reindex || config.boot_error);
    const kbState = $("kbState");
    kbState.classList.toggle("warn", warn);
    kbState.innerHTML = `<i></i>${warn ? "需检查" : "就绪"}`;
    if (!$("docsModal").hidden) renderDocsModal();
  }

  function applyBootstrap(data) {
    state.bootstrap = data;
    state.stats = data.stats;
    state.documents = data.documents || [];
    state.sessions = data.sessions || [];
    renderPermissions();
    renderMode();
    renderStats();
    renderSessions();
    if (!$("docsModal").hidden) renderDocsModal();
    if (!state.activeResult) renderInspector();
  }

  async function refreshBootstrap() {
    const data = await api("/api/bootstrap");
    applyBootstrap(data);
    return data;
  }

  // -------------------------------------------------------------------- layout

  function initInspectorPreference() {
    const narrow = window.matchMedia("(max-width: 1179px)").matches;
    const stored = storageGet("ka_inspector");
    state.inspectorOpen = narrow ? false : stored !== "closed";
    $("app").classList.toggle("inspector-open", state.inspectorOpen);
  }

  function setInspector(open) {
    state.inspectorOpen = Boolean(open);
    $("app").classList.toggle("inspector-open", state.inspectorOpen);
    if (!window.matchMedia("(max-width: 1179px)").matches) {
      storageSet("ka_inspector", state.inspectorOpen ? "open" : "closed");
    }
  }

  function openInspector(force = false) {
    if (force) setInspector(true);
    else setInspector(!state.inspectorOpen);
  }

  function openSidebar() {
    $("app").classList.add("sidebar-open");
  }

  function closeSidebar() {
    $("app").classList.remove("sidebar-open");
  }

  // -------------------------------------------------------------------- welcome

  function showEmptyConversation() {
    state.activeSessionId = null;
    state.messages = [];
    state.activeResult = null;
    state.pendingRef = null;
    storageRemove("ka_active_session");
    $("pageTitle").textContent = "新对话";
    renderMessages();
    renderInspector();
    updateInspectorCount();
    renderSessions();
    if (window.matchMedia("(max-width: 1179px)").matches) {
      setInspector(false);
    }
    closeSidebar();
    autoGrow();
  }

  function newChat() {
    if (state.streaming) {
      showToast("请先等待当前回答结束，或点击“停止”。");
      return;
    }
    showEmptyConversation();
    $("questionInput").focus();
  }

  // ------------------------------------------------------------------- sessions

  function renderSessions() {
    const list = $("sessionList");
    const sessions = state.sessions || [];
    $("sessionCount").textContent = String(sessions.length);
    if (!sessions.length) {
      list.innerHTML = '<div class="session-empty">还没有对话。从一个问题开始，会话会保存在本机。</div>';
      return;
    }
    list.innerHTML = sessions.map((session) => `
      <div class="session-item ${session.id === state.activeSessionId ? "active" : ""}" data-session-id="${escapeHtml(session.id)}">
        <button class="session-main" type="button" data-action="open-session" title="${escapeHtml(session.title)}">
          <span class="session-title">${escapeHtml(session.title)}</span>
          <span class="session-meta">${session.message_count} 条消息 · ${relativeTime(session.updated_at)}</span>
        </button>
        <button class="session-delete" type="button" data-action="delete-session" aria-label="删除对话 ${escapeHtml(session.title)}" title="删除对话">${icon("trash")}</button>
      </div>`).join("");
  }

  async function refreshSessionsOnly() {
    try {
      const data = await api("/api/sessions?limit=40");
      state.sessions = data.sessions || [];
      renderSessions();
      const active = state.sessions.find((session) => session.id === state.activeSessionId);
      if (active) $("pageTitle").textContent = active.title;
    } catch (_) { /* non-critical refresh */ }
  }

  async function loadSession(sessionId) {
    if (state.streaming) {
      showToast("请先等待当前回答结束。");
      return;
    }
    try {
      const session = await api(`/api/sessions/${encodeURIComponent(sessionId)}`);
      state.activeSessionId = session.id;
      state.messages = (session.messages || []).map((message) => {
        if (message.role === "assistant") {
          return {
            role: "assistant",
            content: message.content,
            meta: message.meta || null,
            pending: false,
            error: null,
            stages: [],
            streamText: "",
          };
        }
        return { role: message.role, content: message.content };
      });
      const lastResult = [...state.messages].reverse().find((message) => message.role === "assistant" && message.meta);
      state.activeResult = lastResult ? lastResult.meta : null;
      storageSet("ka_active_session", session.id);
      $("pageTitle").textContent = session.title;
      renderSessions();
      renderMessages();
      renderInspector();
      if (state.activeResult) {
        setActiveTab((state.activeResult.citations || []).length || (state.activeResult.web_results || []).length ? "evidence" : "trace");
      } else {
        setActiveTab("evidence");
      }
      updateInspectorCount();
      closeSidebar();
      scrollToBottom(false);
    } catch (error) {
      showToast(error.message || "会话读取失败", "error");
      if (/不存在/.test(error.message || "")) {
        storageRemove("ka_active_session");
        await refreshSessionsOnly();
      }
    }
  }

  async function deleteSession(sessionId) {
    const session = state.sessions.find((item) => item.id === sessionId);
    if (!window.confirm(`确定删除对话“${session ? session.title : sessionId}”吗？\n本地会话记录会被移除。`)) return;
    try {
      await api(`/api/sessions/${encodeURIComponent(sessionId)}`, { method: "DELETE" });
      if (state.activeSessionId === sessionId) showEmptyConversation();
      await refreshSessionsOnly();
      showToast("对话已删除");
    } catch (error) {
      showToast(error.message || "删除失败", "error");
    }
  }

  // ------------------------------------------------------------------- messages

  function resultModeLabel(meta) {
    const app = state.bootstrap && state.bootstrap.app;
    const generative = app && state.bootstrap.config.llm_provider !== "extractive";
    const labels = {
      extractive_rag: "离线模式 · 抽取式 RAG",
      llm_rag: "生成式 RAG · 已校验引用",
      extractive_agent: "离线模式 · 工具调用",
      llm_agent: "ReAct Agent · 工具调用",
      extractive_fallback: "离线回退 · 抽取式 RAG",
      offline_chat: "离线模式 · 日常对话",
      llm_chat: "通用对话 · 自然交流",
      insufficient: "证据不足 · 已拒答",
      max_steps: "达到推理步数上限",
    };
    let label = labels[meta.answer_mode] || "已作答";
    if (generative && (meta.warnings || []).length && /回退/.test(meta.warnings.join(" "))) {
      label += " · 已回退";
    }
    return label;
  }

  function renderAnswerText(text, meta) {
    const citations = new Set((meta && meta.citations ? meta.citations : []).map((item) => Number(item.ref)));
    return String(text ?? "").split(/(\[\d+\])/g).map((part) => {
      const match = part.match(/^\[(\d+)\]$/);
      if (match && citations.has(Number(match[1]))) {
        return `<button class="cite-ref" type="button" data-citation-ref="${match[1]}" title="查看证据 ${match[1]}">${match[1]}</button>`;
      }
      return escapeHtml(part).replace(/\n/g, "<br>");
    }).join("");
  }

  function pendingBodyHtml(message) {
    const stages = message.stages || [];
    const stageHtml = stages.length ? `
      <div class="stage-list">
        ${stages.map((stage) => `
          <div class="stage-item ${escapeHtml(stage.status || "running")}">
            <span class="stage-icon">${icon(stage.status === "error" ? "alert" : "check")}</span>
            <div class="stage-copy">
              <div class="stage-label">${escapeHtml(stage.label || "处理中")}</div>
              ${stage.detail ? `<div class="stage-detail">${escapeHtml(stage.detail)}</div>` : ""}
            </div>
          </div>`).join("")}
      </div>` : "";
    const streamed = message.streamText ? `<div class="stream-text">${escapeHtml(message.streamText)}</div>` : "";
    const divider = stageHtml && streamed ? '<div class="pending-divider"></div>' : "";
    const thinking = streamed ? "" : `
      <div class="thinking-line">
        <span class="dots"><i></i><i></i><i></i></span>
        <span>${stageHtml ? "正在组织最终回答…" : "正在准备回应…"}</span>
      </div>`;
    return `<div class="assistant-card pending">${stageHtml}${divider}${streamed}${thinking}</div>`;
  }

  function assistantBodyHtml(message, index) {
    const pending = Boolean(message.pending);
    const modeText = pending
      ? "检索 · 推理 · 校验"
      : message.error
        ? "请求未完成"
        : resultModeLabel(message.meta || {});
    let card = "";
    if (pending) {
      card = pendingBodyHtml(message);
    } else if (message.error) {
      card = `<div class="assistant-card error"><div class="error-text">${escapeHtml(message.error)}</div></div>`;
    } else if (message.meta) {
      const meta = message.meta;
      const citations = meta.citations || [];
      const webResults = meta.web_results || [];
      const actions = meta.trace ? meta.trace.filter((step) => step.kind === "action") : [];
      let status = "";
      if (citations.length) {
        status = `<span class="answer-status">${icon("shield")}已引用 ${citations.length} 个证据片段</span>`;
      } else if (webResults.length) {
        status = `<span class="answer-status">${icon("search")}联网检索 ${webResults.length} 条线索</span>`;
      } else if (meta.route === "chat") {
        status = `<span class="answer-status">${icon("spark")}日常对话 · 轻松交流</span>`;
      } else if (meta.route === "insufficient") {
        status = `<span class="answer-status is-warning">${icon("shield")}证据不足 · 已拒答</span>`;
      } else if (actions.length) {
        status = `<span class="answer-status">${icon("tool")}已调用工具 · ${escapeHtml(actions[actions.length - 1].label.replace("工具 · ", ""))}</span>`;
      } else {
        status = `<span class="answer-status">${icon("spark")}已生成回答</span>`;
      }
      const warnings = (meta.warnings || []).length
        ? `<div class="assistant-footnote">提示：${escapeHtml(meta.warnings.join(" "))}</div>`
        : "";
      const ticketNotice = ticketNoticeHtml(meta.question_ticket, meta.question_category);
      card = `
        <div class="assistant-card">
          <div class="answer-text">${renderAnswerText(meta.answer || message.content, meta)}</div>
          <div class="answer-actions">
            ${status}
            <button class="action-btn" type="button" data-action="copy-answer">${icon("copy")}复制</button>
            <button class="action-btn" type="button" data-action="open-evidence">${icon("search")}证据</button>
            <button class="action-btn" type="button" data-action="open-trace">${icon("clock")}轨迹</button>
          </div>
        </div>
        ${warnings}${ticketNotice}`;
    } else {
      card = `<div class="assistant-card"><div class="answer-text">${escapeHtml(message.content || "")}</div></div>`;
    }
    return `
      <div class="assistant-head">
        <span class="assistant-name">知源</span>
        <span class="assistant-mode">${escapeHtml(modeText)}</span>
      </div>
      ${card}`;
  }

  function renderMessages() {
    const container = $("messages");
    const welcome = $("welcome");
    welcome.hidden = state.messages.length > 0;
    container.innerHTML = state.messages.map((message, index) => {
      if (message.role === "user") {
        return `<div class="message user" data-message-index="${index}"><div class="user-bubble">${escapeHtml(message.content)}</div></div>`;
      }
      return `
        <div class="message assistant ${message.pending ? "pending-message" : ""}" data-message-index="${index}">
          <div class="assistant-avatar" aria-hidden="true">知</div>
          <div class="assistant-body">${assistantBodyHtml(message, index)}</div>
        </div>`;
    }).join("");
  }

  function updatePendingView() {
    const target = state.pendingRef && state.messages.includes(state.pendingRef)
      ? state.pendingRef
      : [...state.messages].reverse().find((message) => message.role === "assistant" && (message.pending || message.error));
    const index = target ? state.messages.indexOf(target) : -1;
    if (index < 0) {
      renderMessages();
      return;
    }
    const node = document.querySelector(`.message[data-message-index="${index}"]`);
    if (!node) {
      renderMessages();
      scrollToBottom(false);
      return;
    }
    const body = node.querySelector(".assistant-body");
    if (body) body.innerHTML = assistantBodyHtml(state.messages[index], index);
    scrollToBottom(false);
  }

  function handleStage(message, event) {
    const stages = message.stages || (message.stages = []);
    const running = [...stages].reverse().find((item) => item.stage === event.stage && item.status === "running");
    if (event.status === "start") {
      if (running && ["retrieve", "answer", "plan"].includes(event.stage)) {
        running.label = event.label || running.label;
        running.detail = event.detail || running.detail;
      } else {
        stages.push({
          stage: event.stage || "step",
          status: "running",
          label: event.label || "处理中",
          detail: event.detail || "",
        });
      }
      return;
    }
    if (running) {
      running.status = event.status === "error" ? "error" : "done";
      running.label = event.label || running.label;
      running.detail = event.detail || running.detail || "";
      return;
    }
    stages.push({
      stage: event.stage || "step",
      status: event.status === "error" ? "error" : "done",
      label: event.label || "完成",
      detail: event.detail || "",
    });
  }

  function setStreaming(streaming) {
    state.streaming = Boolean(streaming);
    const button = $("sendBtn");
    button.classList.toggle("stop", state.streaming);
    $("sendLabel").textContent = state.streaming ? "停止" : "发送";
    button.setAttribute("aria-label", state.streaming ? "停止生成" : "发送问题");
    button.innerHTML = `<span id="sendLabel">${state.streaming ? "停止" : "发送"}</span>${icon(state.streaming ? "stop" : "send")}`;
  }

  function abortStream() {
    if (state.streamAbort) state.streamAbort.abort();
  }

  function applyResult(pending, result) {
    pending.pending = false;
    pending.error = null;
    pending.meta = result;
    pending.content = result.answer || "";
    pending.streamText = "";
    pending.stages = [];
    state.activeResult = result;
    if (result.session_id) {
      state.activeSessionId = result.session_id;
      storageSet("ka_active_session", result.session_id);
    }
    renderMessages();
    renderInspector();
    updateInspectorCount();
    setActiveTab((result.citations || []).length || (result.web_results || []).length ? "evidence" : "trace");
    scrollToBottom(false);
    refreshSessionsOnly().then(() => {
      const active = state.sessions.find((session) => session.id === state.activeSessionId);
      if (active) $("pageTitle").textContent = active.title;
    });
  }

  async function sendQuestion(rawQuestion) {
    const question = String(rawQuestion ?? "").trim();
    if (!question || state.streaming) return;
    if (!state.bootstrap) {
      showToast("服务尚未就绪，请刷新页面重试。", "error");
      return;
    }
    if (question.length > 4000) {
      showToast("问题过长（最多 4000 个字符）。", "error");
      return;
    }
    state.messages.push({ role: "user", content: question });
    const pending = {
      role: "assistant",
      pending: true,
      error: null,
      meta: null,
      stages: [],
      streamText: "",
      content: "",
    };
    state.messages.push(pending);
    state.pendingRef = pending;
    state.activeResult = null;
    $("questionInput").value = "";
    autoGrow();
    renderMessages();
    renderInspector();
    updateInspectorCount();
    setStreaming(true);
    scrollToBottom(false);

    const controller = new AbortController();
    state.streamAbort = controller;
    let gotResult = false;
    try {
      const response = await fetch("/api/chat/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question, session_id: state.activeSessionId }),
        signal: controller.signal,
      });
      if (!response.ok) {
        let message = `请求失败（${response.status}）`;
        try {
          const payload = await response.json();
          if (payload && payload.error) message = payload.error;
        } catch (_) { /* keep fallback */ }
        throw new Error(message);
      }
      if (!response.body) throw new Error("当前浏览器不支持流式响应。");
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      const handleLine = (line) => {
        const trimmed = line.trim();
        if (!trimmed) return;
        let event;
        try { event = JSON.parse(trimmed); } catch (_) { return; }
        if (event.type === "stage") {
          handleStage(pending, event);
          updatePendingView();
        } else if (event.type === "token") {
          pending.streamText = (pending.streamText || "") + (event.text || "");
          updatePendingView();
        } else if (event.type === "result") {
          gotResult = true;
          applyResult(pending, event.data);
        } else if (event.type === "error") {
          throw new Error(event.message || "生成回答失败");
        }
      };
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let newline;
        while ((newline = buffer.indexOf("\n")) >= 0) {
          handleLine(buffer.slice(0, newline));
          buffer = buffer.slice(newline + 1);
        }
      }
      buffer += decoder.decode();
      if (buffer.trim()) handleLine(buffer);
      if (!gotResult) throw new Error("连接提前结束，未收到完整回答。");
    } catch (error) {
      if (error && error.name === "AbortError") {
        pending.pending = false;
        pending.error = "已停止本次生成。";
        pending.stages = [];
        updatePendingView();
        showToast("已停止生成");
      } else {
        pending.pending = false;
        pending.error = (error && error.message) || "请求失败，请稍后重试。";
        updatePendingView();
        showToast(pending.error, "error", 4500);
      }
    } finally {
      state.streamAbort = null;
      if (state.pendingRef === pending) state.pendingRef = null;
      setStreaming(false);
      if (pending.pending) {
        pending.pending = false;
        updatePendingView();
      }
      scrollToBottom(false);
      $("questionInput").focus();
    }
  }

  // ------------------------------------------------------------------ inspector

  function setActiveTab(tab) {
    document.querySelectorAll(".inspector-tab").forEach((button) => {
      const active = button.dataset.tab === tab;
      button.classList.toggle("active", active);
      button.setAttribute("aria-selected", active ? "true" : "false");
    });
    $("evidencePane").classList.toggle("active", tab === "evidence");
    $("tracePane").classList.toggle("active", tab === "trace");
    $("inspectorScroll").scrollTop = 0;
  }

  function updateInspectorCount() {
    const count = state.activeResult ? ((state.activeResult.citations || []).length + (state.activeResult.web_results || []).length) : 0;
    const badge = $("evidenceCount");
    badge.textContent = String(count);
    badge.hidden = count === 0;
  }

  function emptyInspectorHtml(mode) {
    if (mode === "trace") {
      return `
        <div class="pane-empty">
          <div class="pane-empty-icon">${icon("clock")}</div>
          <div class="pane-empty-title">每次回答都有迹可循</div>
          <div class="pane-empty-copy">检索、模型判断与工具调用会按顺序记录在这里，方便复盘与撰写实验记录。</div>
          <div class="empty-pipeline">
            <div class="empty-pipeline-step"><span class="empty-pipeline-no">1</span><div><strong>混合检索</strong><small>BM25 与向量各自排序，再经 RRF 融合</small></div></div>
            <div class="empty-pipeline-step"><span class="empty-pipeline-no">2</span><div><strong>证据判定</strong><small>覆盖不足就转入工具调用</small></div></div>
            <div class="empty-pipeline-step"><span class="empty-pipeline-no">3</span><div><strong>带证作答</strong><small>引用编号与原文片段一一对应</small></div></div>
          </div>
        </div>`;
    }
    const bootError = state.bootstrap && state.bootstrap.config.boot_error;
    return `
      <div class="pane-empty">
        <div class="pane-empty-icon">${icon("layers")}</div>
        <div class="pane-empty-title">证据会出现在这里</div>
        <div class="pane-empty-copy">当你提出问题后，被引用的原文片段、章节与检索分数都会显示在这里，点击正文里的编号即可定位。</div>
      </div>
      ${bootError ? `<div class="warning-box"><span>${icon("alert")}</span><p>知识库初始化未完成：${escapeHtml(bootError)}</p></div>` : ""}`;
  }

  function evidenceCardHtml(item, cited) {
    const ref = item.ref;
    const title = item.title || "未命名资料";
    const sub = [item.heading || "", item.source || ""].filter(Boolean).join(" · ");
    const chips = [
      `<span class="score-chip">融合 ${Number(item.score || 0).toFixed(4)}</span>`,
      `<span class="score-chip">BM25 ${Number(item.bm25_score || 0).toFixed(3)}${item.bm25_rank !== null && item.bm25_rank !== undefined ? ` · #${Number(item.bm25_rank) + 1}` : ""}</span>`,
      `<span class="score-chip">向量 ${Number(item.vector_score || 0).toFixed(3)}${item.vector_rank !== null && item.vector_rank !== undefined ? ` · #${Number(item.vector_rank) + 1}` : ""}</span>`,
    ].join("");
    return `
      <article class="evidence-card ${cited ? "" : "uncited"}" ${cited && ref ? `data-evidence-ref="${ref}"` : ""} data-chunk-id="${escapeHtml(item.chunk_id)}" tabindex="-1">
        <div class="evidence-card-head">
          <span class="ref-badge">${cited && ref ? ref : "·"}</span>
          <div>
            <h3 class="evidence-title">${escapeHtml(title)}</h3>
            <div class="evidence-sub">${escapeHtml(sub)}</div>
          </div>
        </div>
        <div class="evidence-text">${escapeHtml(item.text || "")}</div>
        <div class="evidence-foot">
          ${chips}
          <button class="copy-source" type="button" data-copy-chunk="${escapeHtml(item.chunk_id)}">${icon("copy")}复制出处</button>
        </div>
      </article>`;
  }

  function webResultsHtml(results) {
    if (!results || !results.length) return "";
    return `
      <div class="evidence-separator">联网检索</div>
      <div class="web-results">
        ${results.map((result) => {
          const url = safeUrl(result.url);
          const title = escapeHtml(result.title || "未命名结果");
          const snippet = result.snippet ? `<div class="web-result-snippet">${escapeHtml(result.snippet)}</div>` : "";
          const inner = `<div class="web-result-title">${title}</div><span class="web-result-url">${escapeHtml(result.url || "")}</span>${snippet}`;
          return url
            ? `<a class="web-result" href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer">${inner}</a>`
            : `<div class="web-result">${inner}</div>`;
        }).join("")}
      </div>`;
  }

  function warningsHtml(warnings) {
    if (!warnings || !warnings.length) return "";
    return `<div class="warning-box">${icon("alert")}<p>${warnings.map((warning) => escapeHtml(warning)).join("<br>")}</p></div>`;
  }

  function ticketNoticeHtml(ticket, category) {
    if (!ticket) return "";
    const status = String(ticket.status || "");
    const count = Number(ticket.ask_count || 0);
    const people = Number(ticket.asker_count || 0);
    let message = "";
    if (status === "pending_manager") {
      message = count > 1
        ? `这个问题已有 ${count} 次提问，已转给经理。回复会出现在左侧「我的提问」里。`
        : "资料里没找到，已转给经理。回复会出现在左侧「我的提问」里。";
    } else if (status === "pending_boss") {
      message = "经理暂时也没答上来，已升级给老板。回复会出现在左侧「我的提问」里。";
    } else if (status === "answered") {
      message = ticket.answered_by_name
        ? `已由${ticket.answered_by_name}回复，可在左侧「我的提问」查看。`
        : "已由经理或老板回复，可在左侧「我的提问」查看。";
    } else {
      message = "问题已记录，可在左侧「我的提问」查看进展。";
    }
    const categoryText = category && category.label ? `<strong>${escapeHtml(category.label)}</strong> · ` : "";
    const classes = status === "answered" ? "ticket-notice is-published" : "ticket-notice";
    return `<div class="${classes}">${icon("inbox")}<span>${categoryText}${escapeHtml(message)}${people > 1 ? `（${people} 位同事问过）` : ""}</span></div>`;
  }

  function evidencePaneHtml(result) {
    if (!result) return emptyInspectorHtml("evidence");
    const citations = result.citations || [];
    const evidence = result.evidence || [];
    const citedChunks = new Set(citations.map((item) => item.chunk_id));
    const extras = evidence.filter((item) => !citedChunks.has(item.chunk_id));
    const coverage = result.retrieval && Number.isFinite(Number(result.retrieval.coverage))
      ? `${Math.round(Number(result.retrieval.coverage) * 100)}%`
      : null;
    const warnings = warningsHtml(result.warnings || []);
    const webResults = webResultsHtml(result.web_results || []);
    let html = warnings;
    if (result.route === "chat") {
      html += `
        <div class="pane-empty">
          <div class="pane-empty-icon">${icon("spark")}</div>
          <div class="pane-empty-title">这是一次日常对话</div>
          <div class="pane-empty-copy">日常交流不强制引用知识库。涉及公司制度、流程或数据时，知源仍会先检索并给出原文出处。</div>
        </div>`;
      return html;
    }
    if (citations.length) {
      html += `
        <div class="evidence-intro">
          <div><strong>回答引用的证据</strong><span>编号与正文中的引用对应，可回到原文核对</span></div>
          ${coverage ? `<span class="confidence-chip">关键词覆盖 ${coverage}</span>` : ""}
        </div>
        ${citations.map((item) => evidenceCardHtml(item, true)).join("")}`;
    } else if (!webResults) {
      const hasTool = (result.trace || []).some((step) => step.kind === "action");
      const title = result.route === "insufficient" || result.route === "max_steps"
        ? "本次没有足够证据"
        : hasTool ? "本次通过工具完成" : "本次没有引用知识库片段";
      const copy = result.route === "insufficient"
        ? (result.retrieval && result.retrieval.reason) || "没有找到能支撑回答的原文。"
        : hasTool ? "结果来自计算、时间、天气或联网工具，执行细节见“执行轨迹”。" : "回答中没有可直接引用的知识库内容。";
      html += `
        <div class="pane-empty">
          <div class="pane-empty-icon">${icon(result.route === "insufficient" ? "shield" : "tool")}</div>
          <div class="pane-empty-title">${title}</div>
          <div class="pane-empty-copy">${escapeHtml(copy)}</div>
        </div>`;
    }
    html += webResults;
    if (extras.length) {
      html += `
        <details class="extra-evidence">
          <summary>其他召回片段（${extras.length}）</summary>
          ${extras.map((item) => evidenceCardHtml(item, false)).join("")}
        </details>`;
    }
    return html;
  }

  function traceIcon(kind) {
    return {
      retrieve: "search",
      action: "tool",
      model: "spark",
      answer: "check",
      warning: "alert",
      follow_up: "layers",
      intent: "spark",
    }[kind] || "clock";
  }

  function routeLabel(result) {
    if (result.route === "rag" || result.route === "rag_fallback") return "RAG 带证作答";
    if (result.route === "agent") return "Agent 工具路径";
    if (result.route === "chat") return "日常对话";
    if (result.route === "insufficient") return "证据不足 · 拒答";
    if (result.route === "max_steps") return "达到最大步数";
    return result.route || "未知路径";
  }

  function tracePaneHtml(result) {
    if (!result || !(result.trace || []).length) return emptyInspectorHtml("trace");
    const trace = result.trace || [];
    const timing = result.timing_ms || {};
    const summary = [
      `<span class="trace-chip">${escapeHtml(routeLabel(result))}</span>`,
      `<span class="trace-chip">总耗时 ${formatMs(timing.total)}</span>`,
      timing.retrieval !== undefined ? `<span class="trace-chip">检索 ${formatMs(timing.retrieval)}</span>` : "",
      timing.llm ? `<span class="trace-chip">模型 ${formatMs(timing.llm)}</span>` : "",
      timing.tool ? `<span class="trace-chip">工具 ${formatMs(timing.tool)}</span>` : "",
    ].join("");
    return `
      ${warningsHtml(result.warnings || [])}
      <div class="trace-summary">${summary}</div>
      ${trace.map((step) => {
        const duration = Number(step.duration_ms || 0);
        const reason = step.data && step.data.reason ? `<div class="trace-decision"><b>决策摘要</b> · ${escapeHtml(step.data.reason)}</div>` : "";
        return `
          <div class="trace-step kind-${escapeHtml(step.kind || "step")}">
            <div class="trace-rail">${icon(traceIcon(step.kind))}</div>
            <div class="trace-body">
              <div class="trace-top">
                <span class="trace-label">${escapeHtml(step.label || "步骤")}</span>
                ${duration > 0 ? `<span class="trace-duration">${formatMs(duration)}</span>` : ""}
              </div>
              ${step.detail ? `<p class="trace-detail">${escapeHtml(step.detail)}</p>` : ""}
              ${reason}
            </div>
          </div>`;
      }).join("")}`;
  }

  function renderInspector() {
    const result = state.activeResult;
    $("citationCount").textContent = String(result ? ((result.citations || []).length + (result.web_results || []).length) : 0);
    $("traceCount").textContent = String(result ? (result.trace || []).length : 0);
    $("evidencePane").innerHTML = evidencePaneHtml(result);
    $("tracePane").innerHTML = tracePaneHtml(result);
  }

  function focusEvidence(ref) {
    setInspector(true);
    setActiveTab("evidence");
    window.requestAnimationFrame(() => {
      const card = document.querySelector(`.evidence-card[data-evidence-ref="${Number(ref)}"]`);
      if (!card) return;
      card.scrollIntoView({ behavior: "smooth", block: "center" });
      card.classList.add("flash");
      window.setTimeout(() => card.classList.remove("flash"), 1600);
    });
  }

  function copyChunkSource(chunkId) {
    const result = state.activeResult;
    if (!result) return;
    const item = [...(result.citations || []), ...(result.evidence || [])].find((entry) => entry.chunk_id === chunkId);
    if (!item) return;
    const parts = [`《${item.title || "未命名资料"}》`];
    if (item.heading) parts.push(item.heading);
    if (item.source) parts.push(item.source);
    copyText(parts.join(" · "), "出处已复制");
  }

  // ------------------------------------------------------------- question desk

  function questionStatusClass(status) {
    if (status === "pending_boss") return "is-boss";
    if (status === "answered") return "is-answered";
    return "is-pending";
  }

  function questionStatusText(status) {
    return {
      pending_manager: "已转给经理",
      pending_boss: "已升级给老板",
      answered: "已回复",
    }[status] || status || "已记录";
  }

  function questionRoleText(role) {
    return { admin: "老板", manager: "经理", employee: "员工" }[role] || role || "";
  }

  function employeeTicketCard(ticket) {
    const status = String(ticket.status || "");
    const pendingHint = status === "pending_boss"
      ? "经理也没把握，已经转给老板，等回复。"
      : status === "pending_manager"
        ? "已转给经理，等回复。"
        : "还没有回复。";
    const answerHtml = ticket.answer
      ? `<div class="q-answer">${escapeHtml(ticket.answer)}<span class="q-answer-by">— ${escapeHtml(ticket.answered_by_name || "经理/老板")}${ticket.answered_by_role ? `（${escapeHtml(questionRoleText(ticket.answered_by_role))}）` : ""} · ${escapeHtml(formatDate(ticket.answered_at))}</span></div>`
      : `<div class="q-hint">${icon("clock")}<span>${escapeHtml(pendingHint)}</span></div>`;
    return `
      <article class="q-card ${status === "answered" ? "is-answered" : ""}" data-ticket-id="${escapeHtml(ticket.id)}">
        <div class="q-card-head">
          <span class="q-chip">${escapeHtml(ticket.category_label || "其他")}</span>
          <span class="q-status ${questionStatusClass(status)}">${escapeHtml(questionStatusText(status))}</span>
          ${ticket.published_source ? `<span class="q-chip is-published">已补充资料</span>` : ""}
          <span class="q-time">${escapeHtml(relativeTime(ticket.updated_at))}</span>
        </div>
        <div class="q-question">${escapeHtml(ticket.question)}</div>
        <div class="q-meta"><span>提问 ${Number(ticket.ask_count || 0)} 次 · ${Number(ticket.asker_count || 0)} 位同事</span></div>
        ${answerHtml}
      </article>`;
  }

  function managerTicketCard(ticket, role) {
    const status = String(ticket.status || "");
    const canEscalate = role === "manager" && status === "pending_manager";
    const origin = status === "pending_boss"
      ? `由 ${escapeHtml(ticket.escalated_by_name || "经理")} 转给老板`
      : `发起人：${escapeHtml(ticket.asker_name || "同事")}`;
    return `
      <article class="q-card" data-ticket-id="${escapeHtml(ticket.id)}">
        <div class="q-card-head">
          <span class="q-chip">${escapeHtml(ticket.category_label || "其他")}</span>
          <span class="q-status ${questionStatusClass(status)}">${escapeHtml(questionStatusText(status))}</span>
          <span class="q-chip is-count">${Number(ticket.ask_count || 0)} 次 · ${Number(ticket.asker_count || 0)} 人</span>
          <span class="q-time">${escapeHtml(relativeTime(ticket.updated_at))}</span>
        </div>
        <div class="q-question">${escapeHtml(ticket.question)}</div>
        <div class="q-meta"><span>${origin}</span><span>${escapeHtml(formatDate(ticket.created_at))}</span></div>
        <div class="q-actions">
          <textarea class="q-answer-input" data-answer-input="${escapeHtml(ticket.id)}" maxlength="4000" placeholder="写清楚结论和依据，员工会看到这段回复…"></textarea>
          <div class="q-action-row">
            <button class="q-btn primary" type="button" data-question-action="answer" data-ticket-id="${escapeHtml(ticket.id)}">${icon("check")}回复员工</button>
            ${canEscalate ? `<button class="q-btn urgent" type="button" data-question-action="escalate" data-ticket-id="${escapeHtml(ticket.id)}">我也答不了，转给老板</button>` : ""}
          </div>
        </div>
      </article>`;
  }

  function managerAnsweredCard(ticket) {
    const published = Boolean(ticket.published_source);
    const publishHtml = published
      ? `<div class="q-meta"><span>已补充资料：${escapeHtml(ticket.published_title || ticket.published_source)}</span></div>`
      : `<div class="q-action-row"><button class="q-btn primary" type="button" data-question-action="publish" data-ticket-id="${escapeHtml(ticket.id)}">${icon("upload")}补充到资料库</button></div>`;
    return `
      <article class="q-card is-answered" data-ticket-id="${escapeHtml(ticket.id)}">
        <div class="q-card-head">
          <span class="q-chip">${escapeHtml(ticket.category_label || "其他")}</span>
          <span class="q-chip is-count">${Number(ticket.ask_count || 0)} 次 · ${Number(ticket.asker_count || 0)} 人</span>
          ${published ? `<span class="q-chip is-published">已补充资料</span>` : ""}
          <span class="q-time">${escapeHtml(relativeTime(ticket.answered_at || ticket.updated_at))}</span>
        </div>
        <div class="q-question">${escapeHtml(ticket.question)}</div>
        <div class="q-answer">${escapeHtml(ticket.answer || "")}<span class="q-answer-by">— ${escapeHtml(ticket.answered_by_name || "经理/老板")}${ticket.answered_by_role ? `（${escapeHtml(questionRoleText(ticket.answered_by_role))}）` : ""} · ${escapeHtml(formatDate(ticket.answered_at))}</span></div>
        <div class="q-actions">${publishHtml}</div>
      </article>`;
  }

  function hotQuestionCard(item) {
    const published = Boolean(item.published);
    let action = "";
    if (!published && item.answer_ticket_id) {
      action = `<div class="q-action-row"><button class="q-btn primary" type="button" data-question-action="publish" data-ticket-id="${escapeHtml(item.answer_ticket_id)}">${icon("upload")}补充到资料库</button></div>`;
    } else if (!published) {
      action = `<div class="q-hint">${icon("clock")}<span>等经理或老板回复后，再补充为 FAQ 资料。</span></div>`;
    }
    const answer = !published && item.answer_preview
      ? `<div class="q-answer">${escapeHtml(item.answer_preview)}<span class="q-answer-by">— ${escapeHtml(item.answered_by_name || "经理/老板")} 的答复</span></div>`
      : "";
    return `
      <article class="q-card is-hot">
        <div class="q-card-head">
          <span class="q-chip">${escapeHtml(item.category_label || "其他")}</span>
          <span class="q-chip is-count">${Number(item.count || 0)} 次 · ${Number(item.asker_count || 0)} 人</span>
          ${published ? `<span class="q-chip is-published">已补充资料</span>` : `<span class="q-status is-pending">建议补充资料</span>`}
          <span class="q-time">最近 ${escapeHtml(relativeTime(item.last_asked_at))}</span>
        </div>
        <div class="q-question">${escapeHtml(item.question)}</div>
        ${published ? `<div class="q-meta"><span>已补充：${escapeHtml(item.published_title || item.published_source || "资料库")}</span></div>` : ""}
        ${answer}
        ${action}
      </article>`;
  }

  function renderMyQuestions(data) {
    const tickets = data.tickets || [];
    const summary = data.summary || {};
    let html = `
      <div class="q-summary">
        <div class="q-stat"><strong>${Number(summary.pending || 0)}</strong><span>等待回复</span></div>
        <div class="q-stat"><strong>${Number(summary.answered || 0)}</strong><span>已回复</span></div>
        <div class="q-stat"><strong>${Number(summary.total || tickets.length)}</strong><span>我的提问</span></div>
      </div>`;
    if (!tickets.length) {
      html += '<div class="q-empty">还没有需要跟进的问题。<br>当资料里找不到答案时，知源会把问题转给经理，你可以在这里看到进展。</div>';
    } else {
      html += `
        <div class="q-section">
          <div class="q-section-head"><h3>我的问题</h3><p>按最近更新排序</p></div>
          <div class="q-list">${tickets.map(employeeTicketCard).join("")}</div>
        </div>`;
    }
    $("questionsBody").innerHTML = html;
  }

  function renderQuestionBoard(data) {
    const summary = data.summary || {};
    const thresholds = data.thresholds || {};
    const pending = data.pending_tickets || [];
    const hot = data.hot_questions || [];
    const answered = data.answered_tickets || [];
    const categories = data.categories || [];
    const recent = data.recent_events || [];
    const role = String(data.role || "");
    let html = `
      <div class="q-summary">
        <div class="q-stat"><strong>${Number(summary.pending_manager || 0)}</strong><span>待经理处理</span></div>
        <div class="q-stat"><strong>${Number(summary.pending_boss || 0)}</strong><span>待老板处理</span></div>
        <div class="q-stat"><strong>${Number(summary.answered || 0)}</strong><span>已回复</span></div>
        <div class="q-stat"><strong>${Number(summary.hot || 0)}</strong><span>高频问题</span></div>
      </div>`;
    if (!summary.events) {
      html += '<div class="q-empty">问题看板还是空的。<br>员工在资料里问不到答案时，问题会自动分类并出现在这里。</div>';
      $("questionsBody").innerHTML = html;
      return;
    }
    html += `
      <div class="q-section">
        <div class="q-section-head"><h3>待处理</h3><p>${role === "admin" ? "老板可以处理所有待办" : "先回复员工；答不了就转给老板"}</p></div>
        ${pending.length ? `<div class="q-list">${pending.map((ticket) => managerTicketCard(ticket, role)).join("")}</div>` : '<div class="q-empty">现在没有待处理的问题。</div>'}
      </div>`;
    if (hot.length) {
      html += `
        <div class="q-section">
          <div class="q-section-head"><h3>高频问题</h3><p>同一问题 ≥${Number(thresholds.hot_count || 3)} 次且 ≥${Number(thresholds.hot_askers || 2)} 位同事</p></div>
          <div class="q-list">${hot.map(hotQuestionCard).join("")}</div>
        </div>`;
    }
    if (answered.length) {
      html += `
        <div class="q-section">
          <div class="q-section-head"><h3>最近回复</h3><p>答完的问题可以补充为 FAQ 资料</p></div>
          <div class="q-list">${answered.map(managerAnsweredCard).join("")}</div>
        </div>`;
    }
    if (categories.length) {
      html += `
        <div class="q-section">
          <div class="q-section-head"><h3>分类统计</h3><p>共 ${Number(summary.events || 0)} 次提问 · ${Number(summary.askers || 0)} 位同事</p></div>
          <div class="q-summary">
            ${categories.map((item) => `<div class="q-stat"><strong>${Number(item.events || 0)}</strong><span>${escapeHtml(item.label || "其他")} · ${Number(item.askers || 0)} 人</span></div>`).join("")}
          </div>
        </div>`;
    }
    if (recent.length) {
      const outcome = { self_served: "知源已答", ticket_created: "转给经理", ticket_linked: "并入已有问题" };
      html += `
        <div class="q-section">
          <div class="q-section-head"><h3>最近收集</h3><p>只收集与公司资料相关的问题</p></div>
          <ul class="q-recent">
            ${recent.slice(0, 12).map((item) => `<li><span class="q-recent-q">${escapeHtml(item.question)}</span><span class="q-recent-meta">${escapeHtml(item.category_label || "其他")} · ${escapeHtml(outcome[item.outcome] || item.outcome || "")} · ${escapeHtml(item.asker_name || "")}</span></li>`).join("")}
          </ul>
        </div>`;
    }
    $("questionsBody").innerHTML = html;
  }

  function renderQuestionsModal() {
    if (!state.questions) return;
    if (isManager()) renderQuestionBoard(state.questions);
    else renderMyQuestions(state.questions);
  }

  async function loadQuestionsData() {
    if (state.questionsLoading) return;
    state.questionsLoading = true;
    state.questions = null;
    $("questionsBody").innerHTML = '<div class="q-empty">正在读取问题…</div>';
    try {
      state.questions = await api(isManager() ? "/api/questions/dashboard" : "/api/questions/mine");
      renderQuestionsModal();
    } catch (error) {
      $("questionsBody").innerHTML = `<div class="q-empty">${escapeHtml(error.message || "问题列表读取失败")}</div>`;
    } finally {
      state.questionsLoading = false;
    }
  }

  async function openQuestionsModal(trigger) {
    closeSidebar();
    const manager = isManager();
    $("questionsTitle").textContent = manager ? "问题看板" : "我的提问";
    $("questionsSubtitle").textContent = manager
      ? "先回复员工；答不了转给老板。高频问题可以补充为对应分类的 FAQ 资料。"
      : "资料里没找到的问题会转给经理；经理或老板回复后，会出现在这里。";
    state.questions = null;
    openModal("questionsModal", trigger);
    await loadQuestionsData();
  }

  async function submitQuestionAnswer(ticketId, button) {
    const input = document.querySelector(`.q-answer-input[data-answer-input="${ticketId}"]`);
    const answer = input ? input.value.trim() : "";
    if (!answer) {
      showToast("先写要回复给员工的内容。", "error");
      if (input) input.focus();
      return;
    }
    if (button) button.disabled = true;
    try {
      await api(`/api/questions/${encodeURIComponent(ticketId)}/answer`, { method: "POST", body: { answer } });
      showToast("已回复员工。");
      await loadQuestionsData();
    } catch (error) {
      if (button) button.disabled = false;
      showToast(error.message || "回复失败", "error", 4600);
    }
  }

  async function escalateQuestion(ticketId, button) {
    if (button) button.disabled = true;
    try {
      await api(`/api/questions/${encodeURIComponent(ticketId)}/escalate`, { method: "POST", body: {} });
      showToast("已转给老板。");
      await loadQuestionsData();
    } catch (error) {
      if (button) button.disabled = false;
      showToast(error.message || "转交失败", "error", 4600);
    }
  }

  async function publishQuestion(ticketId, button) {
    if (button) button.disabled = true;
    try {
      const response = await api(`/api/questions/${encodeURIComponent(ticketId)}/publish`, { method: "POST", body: {} });
      showToast(`已补充到资料库：${response.title || "FAQ 资料"}`);
      await refreshBootstrap();
      await loadQuestionsData();
    } catch (error) {
      if (button) button.disabled = false;
      showToast(error.message || "补充资料失败", "error", 4600);
    }
  }

  // ------------------------------------------------------------------- modals

  function openModal(id, trigger = null) {
    document.querySelectorAll(".modal-layer").forEach((layer) => { layer.hidden = true; });
    const layer = $(id);
    if (!layer) return;
    state.modalReturnFocus = trigger || document.activeElement;
    layer.hidden = false;
    document.body.classList.add("modal-open");
    const focusable = layer.querySelector("button:not([disabled]), input:not([type='hidden']), a[href], [tabindex='0']");
    if (focusable) window.requestAnimationFrame(() => focusable.focus({ preventScroll: true }));
  }

  function closeModal(id) {
    const layer = $(id);
    if (!layer || layer.hidden) return;
    layer.hidden = true;
    if ([...document.querySelectorAll(".modal-layer")].every((item) => item.hidden)) {
      document.body.classList.remove("modal-open");
    }
    if (state.modalReturnFocus && typeof state.modalReturnFocus.focus === "function") {
      state.modalReturnFocus.focus({ preventScroll: true });
    }
    state.modalReturnFocus = null;
  }

  function closeAnyModal() {
    return [...document.querySelectorAll(".modal-layer")].some((layer) => {
      if (layer.hidden) return false;
      closeModal(layer.id);
      return true;
    });
  }

  function documentKind(source) {
    const match = String(source || "").match(/\.([a-zA-Z0-9]+)$/);
    return (match ? match[1] : "doc").toLowerCase();
  }

  function renderDocsModal() {
    if (!state.bootstrap) return;
    renderPermissions();
    const stats = state.stats || state.bootstrap.stats;
    const docs = state.documents || [];
    const errors = stats.errors || [];
    $("docsSummary").textContent = `${docs.length} 份资料`;
    $("docsSummarySub").textContent = stats.needs_reindex
      ? `索引需要重建（${stats.stale_reason || "配置已变化"}）`
      : `${formatNumber(stats.chunks)} 个片段 · ${formatNumber(stats.total_chars)} 字符 · 构建于 ${formatDate(stats.built_at)}`;
    const errorBox = $("indexErrors");
    if (errors.length) {
      errorBox.hidden = false;
      errorBox.innerHTML = `<strong>有 ${errors.length} 个文件未能入库：</strong>${errors.map((item) => `<div>${escapeHtml(item.source)}：${escapeHtml(item.error)}</div>`).join("")}`;
    } else {
      errorBox.hidden = true;
      errorBox.innerHTML = "";
    }
    const list = $("docsList");
    if (!docs.length) {
      list.innerHTML = isManager()
        ? '<div class="doc-empty">知识库还是空的。<br>从上面的区域选几份资料，知源会把它们切片、向量化并建立可检索的索引。</div>'
        : '<div class="doc-empty">知识库里暂时还没有资料。<br>等老板或经理上传后，你可以在这里查看全文。</div>';
      return;
    }
    list.innerHTML = docs.map((doc) => {
      const kind = documentKind(doc.source);
      return `
        <div class="doc-row" data-doc-id="${escapeHtml(doc.id)}">
          <button class="doc-open" type="button" data-action="view-doc" data-doc-id="${escapeHtml(doc.id)}" title="阅读《${escapeHtml(doc.title)}》全文">
            <span class="doc-icon" data-kind="${escapeHtml(kind)}">${icon("doc")}<strong>${escapeHtml(kind.slice(0, 4))}</strong></span>
            <span class="doc-info">
              <span class="doc-name" title="${escapeHtml(doc.title)}">${escapeHtml(doc.title)}</span>
              <span class="doc-source" title="${escapeHtml(doc.source)}">${escapeHtml(doc.source)}</span>
              <span class="doc-meta">
                <span class="doc-chip">${escapeHtml(doc.loader)}</span>
                <span class="doc-chip">${formatNumber(doc.chunks)} 个片段</span>
                <span class="doc-chip">${formatNumber(doc.chars)} 字符</span>
                <span class="doc-chip">更新于 ${formatDate(doc.modified_at)}</span>
              </span>
            </span>
            <span class="doc-open-hint">${icon("eye")}阅读全文</span>
          </button>
          ${isManager() ? `<button class="doc-delete" type="button" data-action="delete-doc" data-doc-id="${escapeHtml(doc.id)}" aria-label="删除 ${escapeHtml(doc.title)}" title="从知识库移除">${icon("trash")}</button>` : ""}
        </div>`;
    }).join("");
  }

  function showDocsList() {
    state.readingDocumentId = null;
    $("docReaderView").hidden = true;
    $("docsListView").hidden = false;
    const body = document.querySelector("#docsModal .modal-body");
    if (body) body.scrollTop = 0;
  }

  function renderDocumentReader(documentData, chunks) {
    const doc = documentData || {};
    $("docReaderTitle").textContent = doc.title || "未命名资料";
    $("docReaderSource").textContent = doc.source || "";
    $("docReaderMeta").innerHTML = [
      `<span class="doc-chip">${escapeHtml(doc.loader || "资料")}</span>`,
      `<span class="doc-chip">${formatNumber(chunks.length)} 个片段</span>`,
      `<span class="doc-chip">${formatNumber(doc.chars)} 字符</span>`,
      `<span class="doc-chip">更新于 ${formatDate(doc.modified_at)}</span>`,
    ].join("");
    $("docReaderChunks").innerHTML = chunks.length
      ? chunks.map((chunk, index) => `
          <article class="reader-chunk">
            <div class="reader-chunk-head">
              <span class="reader-chunk-no">片段 ${Number.isFinite(Number(chunk.ordinal)) ? Number(chunk.ordinal) + 1 : index + 1}</span>
              ${chunk.heading ? `<span class="reader-chunk-heading">${escapeHtml(chunk.heading)}</span>` : ""}
            </div>
            <div class="reader-chunk-text">${escapeHtml(chunk.text || "")}</div>
          </article>`).join("")
      : '<div class="reader-empty">这份资料没有可显示的片段。</div>';
  }

  async function openDocument(docId) {
    state.readingDocumentId = docId;
    $("docsListView").hidden = true;
    $("docReaderView").hidden = false;
    $("docReaderTitle").textContent = "正在读取…";
    $("docReaderSource").textContent = "";
    $("docReaderMeta").innerHTML = "";
    $("docReaderChunks").innerHTML = '<div class="reader-empty">正在加载资料全文…</div>';
    const body = document.querySelector("#docsModal .modal-body");
    if (body) body.scrollTop = 0;
    try {
      const data = await api(`/api/documents/${encodeURIComponent(docId)}`);
      if (state.readingDocumentId !== docId) return;
      renderDocumentReader(data.document || {}, data.chunks || []);
    } catch (error) {
      if (state.readingDocumentId !== docId) return;
      $("docReaderTitle").textContent = "读取失败";
      $("docReaderChunks").innerHTML = `<div class="reader-empty">${escapeHtml(error.message || "资料读取失败")}</div>`;
    }
  }

  async function openDocsModal(trigger) {
    state.readingDocumentId = null;
    $("docsListView").hidden = false;
    $("docReaderView").hidden = true;
    renderPermissions();
    openModal("docsModal", trigger);
    renderDocsModal();
    try {
      await refreshBootstrap();
    } catch (error) {
      showToast(error.message || "资料列表读取失败", "error");
    }
  }

  function updateProgress(text, percent) {
    const box = $("uploadProgress");
    box.hidden = false;
    box.innerHTML = `${escapeHtml(text)}<div class="upload-progress-track"><div class="upload-progress-bar" style="width:${Math.max(0, Math.min(100, percent))}%"></div></div>`;
  }

  async function handleFiles(fileList) {
    const files = Array.from(fileList || []);
    if (!isManager()) {
      showToast("仅老板或经理可以上传资料。", "error", 4200);
      return;
    }
    if (!files.length || state.uploading || state.reindexing) return;
    const config = state.bootstrap ? state.bootstrap.config : { supported_extensions: [], max_upload_mb: 12 };
    const allowed = new Set((config.supported_extensions || []).map((ext) => ext.toLowerCase()));
    const limit = Number(config.max_upload_mb || 12) * 1024 * 1024;
    const accepted = [];
    for (const file of files) {
      const suffix = (file.name.match(/\.[^.]+$/) || [""])[0].toLowerCase();
      if (!allowed.has(suffix)) {
        showToast(`“${file.name}”的格式暂不支持。`, "error", 4200);
      } else if (file.size > limit) {
        showToast(`“${file.name}”超过 ${config.max_upload_mb} MB 上限。`, "error", 4200);
      } else if (!file.size) {
        showToast(`“${file.name}”是空文件。`, "error", 4200);
      } else {
        accepted.push(file);
      }
    }
    if (!accepted.length) return;
    state.uploading = true;
    $("uploadZone").classList.add("busy");
    $("fileInput").disabled = true;
    let success = 0;
    const failures = [];
    try {
      updateProgress(`准备导入 ${accepted.length} 个文件…`, 0);
      for (let index = 0; index < accepted.length; index += 1) {
        const file = accepted[index];
        updateProgress(`正在导入 ${index + 1}/${accepted.length}：${file.name}`, (index / accepted.length) * 100);
        try {
          const response = await fetch(`/api/documents?filename=${encodeURIComponent(file.name)}`, {
            method: "POST",
            headers: { "Content-Type": "application/octet-stream" },
            body: file,
          });
          let payload = null;
          try { payload = await response.json(); } catch (_) { payload = null; }
          if (!response.ok) throw new Error((payload && payload.error) || `上传失败（${response.status}）`);
          success += 1;
        } catch (error) {
          failures.push(`${file.name}：${error.message || "导入失败"}`);
          updateProgress(`“${file.name}”导入失败，继续处理下一个…`, ((index + 1) / accepted.length) * 100);
        }
      }
      updateProgress(`处理完成：成功 ${success} 个，失败 ${failures.length} 个`, 100);
      await refreshBootstrap();
      renderDocsModal();
      if (failures.length) showToast(`有 ${failures.length} 个文件未导入：${failures[0]}`, "error", 5500);
      else showToast(`已导入 ${success} 个文件并重建索引`);
    } catch (error) {
      showToast(error.message || "导入失败", "error", 4800);
    } finally {
      state.uploading = false;
      $("uploadZone").classList.remove("busy");
      $("fileInput").disabled = false;
      window.setTimeout(() => { $("uploadProgress").hidden = true; }, 2200);
    }
  }

  async function deleteDocument(docId, button) {
    if (!isManager()) {
      showToast("仅老板或经理可以删除资料。", "error", 4200);
      return;
    }
    if (state.docsBusy || state.uploading || state.reindexing) return;
    const doc = state.documents.find((item) => item.id === docId);
    if (!doc) return;
    if (!window.confirm(`确定从知识库移除《${doc.title}》吗？\n源文件会从 ${doc.source} 删除，操作不可撤销。`)) return;
    state.docsBusy = true;
    if (button) button.classList.add("busy");
    try {
      await api(`/api/documents/${encodeURIComponent(docId)}`, { method: "DELETE" });
      await refreshBootstrap();
      renderDocsModal();
      showToast(`已移除《${doc.title}》并更新索引`);
    } catch (error) {
      showToast(error.message || "删除失败", "error", 4600);
    } finally {
      state.docsBusy = false;
      if (button) button.classList.remove("busy");
    }
  }

  async function reindexAll() {
    if (!isManager()) {
      showToast("仅老板或经理可以重建索引。", "error", 4200);
      return;
    }
    if (state.reindexing || state.uploading) return;
    state.reindexing = true;
    const sidebarButton = $("reindexBtn");
    const modalButton = $("modalReindexBtn");
    sidebarButton.classList.add("busy");
    modalButton.classList.add("busy");
    sidebarButton.disabled = true;
    modalButton.disabled = true;
    try {
      const response = await api("/api/reindex", { method: "POST", body: { force: true } });
      await refreshBootstrap();
      const result = response.result || {};
      showToast(`索引已更新：${result.documents ?? "–"} 份资料，${result.chunks ?? "–"} 个片段`);
    } catch (error) {
      showToast(error.message || "索引重建失败", "error", 5000);
    } finally {
      state.reindexing = false;
      sidebarButton.classList.remove("busy");
      modalButton.classList.remove("busy");
      sidebarButton.disabled = false;
      modalButton.disabled = false;
    }
  }

  // -------------------------------------------------------------------- events

  function trapModalFocus(event) {
    const openLayer = [...document.querySelectorAll(".modal-layer")].find((layer) => !layer.hidden);
    if (!openLayer) return;
    const focusable = [...openLayer.querySelectorAll("button:not([disabled]), input:not([disabled]):not([type='hidden']), a[href], [tabindex='0']")]
      .filter((node) => node.offsetParent !== null);
    if (!focusable.length) return;
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }

  function bindEvents() {
    $("composer").addEventListener("submit", (event) => {
      event.preventDefault();
      if (state.streaming) {
        abortStream();
        return;
      }
      const question = $("questionInput").value.trim();
      if (!question) {
        $("questionInput").focus();
        return;
      }
      sendQuestion(question);
    });

    $("questionInput").addEventListener("input", autoGrow);
    $("questionInput").addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
        event.preventDefault();
        if (state.streaming) return;
        const question = $("questionInput").value.trim();
        if (question) sendQuestion(question);
      }
    });

    $("promptGrid").addEventListener("click", (event) => {
      const card = event.target.closest(".prompt-card");
      if (card) sendQuestion(card.dataset.question || "");
    });

    $("newChatBtn").addEventListener("click", newChat);
    $("menuBtn").addEventListener("click", openSidebar);
    $("sidebarClose").addEventListener("click", closeSidebar);
    $("scrim").addEventListener("click", closeSidebar);
    $("inspectorToggle").addEventListener("click", () => openInspector(false));
    $("inspectorClose").addEventListener("click", () => setInspector(false));
    $("inspectorScrim").addEventListener("click", () => setInspector(false));

    document.querySelectorAll(".inspector-tab").forEach((button) => {
      button.addEventListener("click", () => setActiveTab(button.dataset.tab === "trace" ? "trace" : "evidence"));
    });

    $("sessionList").addEventListener("click", (event) => {
      const item = event.target.closest(".session-item");
      if (!item) return;
      const action = event.target.closest("[data-action]");
      if (action && action.dataset.action === "delete-session") {
        deleteSession(item.dataset.sessionId);
      } else if (item.dataset.sessionId) {
        loadSession(item.dataset.sessionId);
      }
    });

    $("messages").addEventListener("click", (event) => {
      const messageNode = event.target.closest(".message");
      const index = messageNode ? Number(messageNode.dataset.messageIndex) : -1;
      const message = state.messages[index];
      const cite = event.target.closest("[data-citation-ref]");
      if (cite) {
        focusEvidence(cite.dataset.citationRef);
        return;
      }
      const action = event.target.closest("[data-action]");
      if (!action) return;
      if (action.dataset.action === "copy-answer") {
        const text = message && message.meta ? message.meta.answer : (message ? message.content : "");
        copyText(text || "", "回答已复制");
      } else if (action.dataset.action === "open-evidence") {
        setInspector(true);
        setActiveTab("evidence");
      } else if (action.dataset.action === "open-trace") {
        setInspector(true);
        setActiveTab("trace");
      }
    });

    $("inspectorScroll").addEventListener("click", (event) => {
      const button = event.target.closest("[data-copy-chunk]");
      if (button) copyChunkSource(button.dataset.copyChunk);
    });

    $("openDocsBtn").addEventListener("click", (event) => openDocsModal(event.currentTarget));
    $("questionsBtn").addEventListener("click", (event) => openQuestionsModal(event.currentTarget));
    $("questionsBody").addEventListener("click", (event) => {
      const button = event.target.closest("[data-question-action]");
      if (!button) return;
      const ticketId = button.dataset.ticketId;
      if (!ticketId) return;
      const action = button.dataset.questionAction;
      if (action === "answer") submitQuestionAnswer(ticketId, button);
      else if (action === "escalate") escalateQuestion(ticketId, button);
      else if (action === "publish") publishQuestion(ticketId, button);
    });
    $("reindexBtn").addEventListener("click", reindexAll);
    $("modalReindexBtn").addEventListener("click", reindexAll);
    $("docReaderBack").addEventListener("click", showDocsList);
    $("aboutBtn").addEventListener("click", (event) => openModal("aboutModal", event.currentTarget));

    document.addEventListener("click", (event) => {
      const closeButton = event.target.closest("[data-close-modal]");
      if (closeButton) closeModal(closeButton.dataset.closeModal);
    });

    $("uploadZone").addEventListener("click", (event) => {
      if (event.target === $("fileInput")) return;
      if (!state.uploading) $("fileInput").click();
    });
    $("uploadZone").addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        if (!state.uploading) $("fileInput").click();
      }
    });
    $("fileInput").addEventListener("change", (event) => {
      const files = event.target.files;
      handleFiles(files).finally(() => { $("fileInput").value = ""; });
    });
    ["dragenter", "dragover"].forEach((name) => {
      $("uploadZone").addEventListener(name, (event) => {
        event.preventDefault();
        if (!state.uploading) $("uploadZone").classList.add("dragging");
      });
    });
    ["dragleave", "dragend"].forEach((name) => {
      $("uploadZone").addEventListener(name, (event) => {
        event.preventDefault();
        $("uploadZone").classList.remove("dragging");
      });
    });
    $("uploadZone").addEventListener("drop", (event) => {
      event.preventDefault();
      $("uploadZone").classList.remove("dragging");
      if (event.dataTransfer && event.dataTransfer.files) handleFiles(event.dataTransfer.files);
    });

    $("docsList").addEventListener("click", (event) => {
      const viewButton = event.target.closest("[data-action='view-doc']");
      if (viewButton) {
        openDocument(viewButton.dataset.docId);
        return;
      }
      const button = event.target.closest("[data-action='delete-doc']");
      if (button) deleteDocument(button.dataset.docId, button);
    });

    $("loginForm").addEventListener("submit", handleLoginSubmit);
    $("loginDemoAccounts").addEventListener("click", (event) => {
      const account = event.target.closest(".login-demo-account");
      if (!account || account.disabled) return;
      $("loginUsername").value = account.dataset.username || "";
      $("loginPassword").value = account.dataset.password || "";
      setLoginError("");
      $("loginPassword").focus();
    });
    $("logoutBtn").addEventListener("click", handleLogout);

    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        if (closeAnyModal()) return;
        if ($("app").classList.contains("sidebar-open")) { closeSidebar(); return; }
        if (window.matchMedia("(max-width: 1179px)").matches && state.inspectorOpen) setInspector(false);
        return;
      }
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        if ($("app").hidden) return;
        event.preventDefault();
        newChat();
        return;
      }
      if (event.key === "Tab") trapModalFocus(event);
    });

    window.addEventListener("resize", () => {
      if (window.innerWidth > 900) closeSidebar();
    });

    const breakpoint = window.matchMedia("(max-width: 1179px)");
    const onBreakpoint = (event) => {
      if (event.matches) setInspector(false);
      else setInspector(storageGet("ka_inspector") !== "closed");
    };
    if (typeof breakpoint.addEventListener === "function") breakpoint.addEventListener("change", onBreakpoint);
    else if (typeof breakpoint.addListener === "function") breakpoint.addListener(onBreakpoint);
  }

  // -------------------------------------------------------------- login flow

  function setLoginError(message) {
    const node = $("loginError");
    if (!node) return;
    node.textContent = String(message || "");
    node.hidden = !message;
  }

  async function loadLoginOptions() {
    const box = $("loginDemo");
    const accountsBox = $("loginDemoAccounts");
    try {
      const options = await api("/api/auth/options");
      const accounts = options.demo_accounts || [];
      if (!accounts.length) {
        box.hidden = true;
        accountsBox.innerHTML = "";
        return;
      }
      accountsBox.innerHTML = accounts.map((account) => {
        const password = account.password || "";
        const badge = String(account.role_label || "用").slice(0, 1);
        return `
          <button class="login-demo-account" type="button" data-role="${escapeHtml(account.role)}" data-username="${escapeHtml(account.username)}" data-password="${escapeHtml(password)}" ${password ? "" : "disabled"}>
            <span class="login-demo-badge">${escapeHtml(badge)}</span>
            <span class="login-demo-info">
              <strong>${escapeHtml(account.role_label || "")} · ${escapeHtml(account.display_name || account.username)}</strong>
              <small>${escapeHtml(account.username)}${password ? ` / ${escapeHtml(password)}` : " / 密码见 .env"}</small>
            </span>
            <span class="login-demo-arrow">${password ? "点击填入" : "需手动输入"}</span>
          </button>`;
      }).join("");
      box.hidden = false;
    } catch (_) {
      box.hidden = true;
    }
  }

  function showLogin(message = "") {
    closeAnyModal();
    closeSidebar();
    $("app").hidden = true;
    $("loginScreen").hidden = false;
    setLoginError(message);
    $("loginSubmit").disabled = false;
    $("loginSubmitLabel").textContent = "登录";
    $("loginPassword").value = "";
    loadLoginOptions();
    window.setTimeout(() => {
      const target = $("loginUsername").value ? $("loginPassword") : $("loginUsername");
      if (target) target.focus();
    }, 60);
  }

  async function enterApp(data) {
    $("loginScreen").hidden = true;
    $("app").hidden = false;
    setLoginError("");
    state.activeSessionId = null;
    state.messages = [];
    state.activeResult = null;
    state.pendingRef = null;
    state.readingDocumentId = null;
    state.streaming = false;
    state.streamAbort = null;
    state.questions = null;
    state.questionsLoading = false;
    $("docsListView").hidden = false;
    $("docReaderView").hidden = true;
    applyBootstrap(data);
    initInspectorPreference();
    const saved = storageGet("ka_active_session");
    if (saved && (data.sessions || []).some((session) => session.id === saved)) {
      await loadSession(saved);
    } else {
      showEmptyConversation();
    }
    if (data.config.boot_error) {
      showToast(`知识库初始化未完成：${data.config.boot_error}`, "error", 6200);
    }
    window.setTimeout(() => $("questionInput").focus(), 80);
  }

  async function handleLoginSubmit(event) {
    event.preventDefault();
    if ($("loginSubmit").disabled) return;
    const username = $("loginUsername").value.trim();
    const password = $("loginPassword").value;
    if (!username || !password) {
      setLoginError("请输入账号和密码。");
      return;
    }
    setLoginError("");
    $("loginSubmit").disabled = true;
    $("loginSubmitLabel").textContent = "正在登录…";
    try {
      await api("/api/auth/login", { method: "POST", body: { username, password } });
      const data = await api("/api/bootstrap");
      $("loginPassword").value = "";
      await enterApp(data);
    } catch (error) {
      setLoginError((error && error.message) || "登录失败，请稍后重试。");
      $("loginSubmit").disabled = false;
      $("loginSubmitLabel").textContent = "登录";
      $("loginPassword").focus();
      $("loginPassword").select();
    }
  }

  async function handleLogout() {
    if (state.streaming) abortStream();
    try {
      await api("/api/auth/logout", { method: "POST", body: {} });
    } catch (_) { /* clearing local state is still safe */ }
    state.bootstrap = null;
    state.stats = null;
    state.documents = [];
    state.sessions = [];
    state.activeSessionId = null;
    state.messages = [];
    state.activeResult = null;
    state.pendingRef = null;
    state.readingDocumentId = null;
    state.streamAbort = null;
    state.streaming = false;
    storageRemove("ka_active_session");
    setStreaming(false);
    $("messages").innerHTML = "";
    $("docsListView").hidden = false;
    $("docReaderView").hidden = true;
    showEmptyConversation();
    showLogin();
  }

  async function init() {
    initInspectorPreference();
    bindEvents();
    autoGrow();
    setStreaming(false);
    try {
      const data = await api("/api/bootstrap");
      await enterApp(data);
    } catch (error) {
      if (error && error.status === 401) {
        showLogin();
        return;
      }
      showLogin((error && error.message) || "无法连接本地服务，请确认知源仍在运行。");
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
