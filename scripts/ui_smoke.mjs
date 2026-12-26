/**
 * Optional browser smoke test for the local Knowledge Ark UI.
 *
 * Requires Node.js 22+ (global WebSocket/fetch) and a Chrome/Edge instance
 * already started with a loopback-only remote debugging port, for example:
 *
 *   msedge --headless=new --remote-debugging-port=9223 --user-data-dir=.tmp/ui-profile
 *
 * Then run:
 *   node scripts/ui_smoke.mjs 9223 docs/screenshots http://127.0.0.1:8765
 *
 * It logs in as manager and employee, verifies role-based library controls,
 * normal chat, citation/evidence rendering, document reading and mobile layout.
 * This is a maintainer helper; mandatory tests use Python's stdlib only.
 */
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";

const port = Number(process.argv[2] || 9223);
const outDir = path.resolve(process.argv[3] || "docs/screenshots");
const baseUrl = (process.argv[4] || "http://127.0.0.1:8765").replace(/\/$/, "");
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
const target = targets.find((item) => item.type === "page");
if (!target) throw new Error("No page target found on the remote debugging port");

const socket = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((resolve, reject) => {
  socket.addEventListener("open", resolve, { once: true });
  socket.addEventListener("error", reject, { once: true });
});

let nextId = 1;
const pending = new Map();
const pageErrors = [];
const screenshots = [];
socket.addEventListener("message", (event) => {
  const message = JSON.parse(event.data);
  if (message.id) {
    const request = pending.get(message.id);
    if (!request) return;
    pending.delete(message.id);
    if (message.error) request.reject(new Error(`${request.method}: ${message.error.message}`));
    else request.resolve(message.result);
    return;
  }
  if (message.method === "Runtime.exceptionThrown") {
    pageErrors.push(message.params.exceptionDetails.text || "runtime exception");
  }
});

function send(method, params = {}) {
  return new Promise((resolve, reject) => {
    const id = nextId++;
    pending.set(id, { resolve, reject, method });
    socket.send(JSON.stringify({ id, method, params }));
  });
}

async function evaluate(expression) {
  const response = await send("Runtime.evaluate", {
    expression,
    returnByValue: true,
    awaitPromise: true,
  });
  if (response.exceptionDetails) {
    throw new Error(response.exceptionDetails.exception?.description || response.exceptionDetails.text);
  }
  return response.result.value;
}

async function waitFor(expression, timeoutMs = 15000) {
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    const value = await evaluate(expression);
    if (value) return value;
    await sleep(120);
  }
  throw new Error(`Timed out waiting for: ${expression}`);
}

async function screenshot(name) {
  await sleep(500);
  const shot = await send("Page.captureScreenshot", { format: "png", fromSurface: true });
  const file = path.join(outDir, name);
  await writeFile(file, Buffer.from(shot.data, "base64"));
  screenshots.push(file);
  return file;
}

async function loginAs(username) {
  await waitFor(`!document.getElementById("loginScreen").hidden`);
  await waitFor(`Boolean(document.querySelector('.login-demo-account[data-username="${username}"]'))`);
  await evaluate(`document.querySelector('.login-demo-account[data-username="${username}"]').click(); true`);
  await waitFor(`document.getElementById("loginUsername").value === ${JSON.stringify(username)} && document.getElementById("loginPassword").value.length > 0`);
  await evaluate(`document.getElementById("loginForm").requestSubmit(); true`);
  await waitFor(
    `!document.getElementById("app").hidden && document.getElementById("docCount").textContent.trim() === "12"`,
    20000,
  );
  await waitFor(`document.getElementById("loginScreen").hidden`);
}

async function newChat() {
  if (await evaluate(`document.getElementById("app").classList.contains("sidebar-open")`)) {
    await evaluate(`document.getElementById("sidebarClose").click(); true`);
  }
  await evaluate(`document.getElementById("newChatBtn").click(); true`);
  await waitFor(`!document.getElementById("welcome").hidden`, 5000);
}

async function waitForAnswer() {
  await waitFor(
    `(() => {
      const error = document.querySelector(".assistant-card.error");
      if (error) return "ERROR:" + error.innerText;
      return Boolean(document.querySelector(".message.assistant:not(.pending-message) .answer-text"));
    })()`,
    120000,
  );
  const errorText = await evaluate(`document.querySelector(".assistant-card.error")?.innerText || ""`);
  if (errorText) throw new Error(`Assistant returned an error card: ${errorText}`);
  await waitFor(`!document.getElementById("sendBtn").classList.contains("stop")`, 5000);
}

async function ask(question) {
  await evaluate(`(() => {
    const input = document.getElementById("questionInput");
    input.value = ${JSON.stringify(question)};
    input.dispatchEvent(new Event("input", { bubbles: true }));
    document.getElementById("composer").requestSubmit();
    return true;
  })()`);
  await waitForAnswer();
}

async function answerInfo() {
  return evaluate(`({
    answer: document.querySelector(".message.assistant .answer-text")?.innerText || "",
    answerMode: document.querySelector(".message.assistant .assistant-mode")?.innerText || "",
    status: document.querySelector(".message.assistant .answer-status")?.innerText || "",
    citeRefs: document.querySelectorAll(".message.assistant .cite-ref").length,
    evidenceText: document.getElementById("evidencePane").innerText,
    traceText: document.getElementById("tracePane").innerText
  })`);
}

async function openDocsAndWait() {
  await evaluate(`document.getElementById("openDocsBtn").click(); true`);
  await waitFor(`!document.getElementById("docsModal").hidden && document.querySelectorAll("#docsList .doc-row").length === 12`);
}

async function logout() {
  await evaluate(`document.getElementById("logoutBtn").click(); true`);
  await waitFor(`!document.getElementById("loginScreen").hidden`, 8000);
}

await mkdir(outDir, { recursive: true });
await send("Page.enable");
await send("Runtime.enable");
await send("Log.enable");
await send("Network.enable");
await send("Network.clearBrowserCookies");
await send("Storage.clearDataForOrigin", { origin: baseUrl, storageTypes: "local_storage" });
await send("Emulation.setDeviceMetricsOverride", {
  width: 1440,
  height: 980,
  deviceScaleFactor: 1,
  mobile: false,
});
await send("Page.navigate", { url: `${baseUrl}/` });
await waitFor(`document.readyState === "complete" && Boolean(document.getElementById("loginForm"))`);
await waitFor(`!document.getElementById("loginScreen").hidden && Boolean(document.querySelector(".login-demo-account"))`);
const login = await evaluate(`({
  heading: document.querySelector(".login-card-head h2")?.innerText || "",
  accounts: [...document.querySelectorAll(".login-demo-account")].map((node) => node.dataset.username),
  appHidden: document.getElementById("app").hidden
})`);
if (!login.appHidden || login.accounts.length !== 3) throw new Error(`Login screen check failed: ${JSON.stringify(login)}`);
await screenshot("ui-login.png");

// ---------------------------------------------------------- manager session
await loginAs("manager");
const managerHome = await evaluate(`({
  role: document.getElementById("userRole").innerText,
  name: document.getElementById("userName").innerText,
  docsButton: document.getElementById("openDocsBtn").innerText,
  reindexHidden: document.getElementById("reindexBtn").hidden
})`);
if (managerHome.role !== "经理" || managerHome.reindexHidden) {
  throw new Error(`Manager permissions check failed: ${JSON.stringify(managerHome)}`);
}
await newChat();
await screenshot("ui-home.png");
const home = await evaluate(`({
  title: document.title,
  docCount: document.getElementById("docCount").textContent,
  chunkCount: document.getElementById("chunkCount").textContent,
  promptCards: document.querySelectorAll(".prompt-card").length,
  chatHint: document.querySelector(".chat-hint")?.innerText || "",
  overflow: document.documentElement.scrollWidth > window.innerWidth + 1
})`);

await evaluate(`document.querySelector('.prompt-card[data-question*="年假"]').click(); true`);
await waitForAnswer();
await waitFor(`document.querySelectorAll("#evidencePane .evidence-card").length > 0`, 5000);
const rag = await answerInfo();
if (!rag.answer.includes("5 天") || rag.citeRefs < 1 || !rag.evidenceText.includes("员工假期与考勤制度")) {
  throw new Error(`RAG rendering check failed: ${JSON.stringify(rag)}`);
}
await screenshot("ui-answer.png");
await evaluate(`document.querySelector(".message.assistant .cite-ref").click(); true`);
const citationFlash = await waitFor(`Boolean(document.querySelector(".evidence-card.flash"))`, 3000);

await newChat();
await ask("请计算 (1280 * 0.85 + 60) / 2 等于多少？");
const tool = await answerInfo();
if (!tool.answer.includes("574") || !tool.traceText.includes("安全计算器")) {
  throw new Error(`Tool rendering check failed: ${JSON.stringify(tool)}`);
}
await screenshot("ui-tool.png");

await newChat();
await ask("你好！");
const chat = await answerInfo();
if (!chat.answer.trim() || chat.answer.includes("没有足够依据") || !chat.traceText.includes("识别为日常对话")) {
  throw new Error(`Normal chat rendering check failed: ${JSON.stringify(chat)}`);
}
await screenshot("ui-chat.png");

await newChat();
await ask("在北京出差住酒店，一晚最多能报多少钱？");
const paraphrase = await answerInfo();
if (!paraphrase.answer.includes("600 元")) {
  throw new Error(`Paraphrase rendering check failed: ${JSON.stringify(paraphrase)}`);
}

await newChat();
await ask("公司是否在火星设有研发中心？");
const refusal = await answerInfo();
const refusalIsHonest = /没有|没找到|没提到|无法确认|不能确认|没有足够|不能确定/.test(refusal.answer)
  && !refusal.traceText.includes("日常对话");
if (!refusalIsHonest) {
  throw new Error(`Refusal rendering check failed: ${JSON.stringify(refusal)}`);
}

await newChat();
await openDocsAndWait();
const library = await evaluate(`({
  rows: document.querySelectorAll("#docsList .doc-row").length,
  summary: document.getElementById("docsSummary").innerText,
  uploadHidden: document.getElementById("uploadZone").hidden,
  reindexHidden: document.getElementById("modalReindexBtn").hidden,
  deleteButtons: document.querySelectorAll("#docsList .doc-delete").length,
  readOnlyHidden: document.getElementById("docsReadOnlyNote").hidden
})`);
if (library.uploadHidden || library.reindexHidden || library.deleteButtons !== 12 || !library.readOnlyHidden) {
  throw new Error(`Manager library permissions check failed: ${JSON.stringify(library)}`);
}
await screenshot("ui-library.png");
await evaluate(`(() => {
  const button = [...document.querySelectorAll("#docsList .doc-open")]
    .find((node) => node.innerText.includes("员工假期与考勤制度"));
  if (!button) throw new Error("leave policy document not found in library");
  button.click();
  return true;
})()`);
await waitFor(`!document.getElementById("docReaderView").hidden && document.querySelectorAll("#docReaderChunks .reader-chunk").length > 0`);
const managerReader = await evaluate(`({
  title: document.getElementById("docReaderTitle").innerText,
  source: document.getElementById("docReaderSource").innerText,
  chunks: document.querySelectorAll("#docReaderChunks .reader-chunk").length,
  text: document.getElementById("docReaderChunks").innerText.slice(0, 300)
})`);
await screenshot("ui-document.png");
await evaluate(`document.getElementById("docReaderBack").click(); true`);
await waitFor(`!document.getElementById("docsListView").hidden`);
await evaluate(`document.querySelector("#docsModal .modal-head [data-close-modal]").click(); true`);
await waitFor(`document.getElementById("docsModal").hidden`);

await logout();
await loginAs("employee");
const employeeHome = await evaluate(`({
  role: document.getElementById("userRole").innerText,
  name: document.getElementById("userName").innerText,
  docsButton: document.getElementById("openDocsBtn").innerText,
  reindexHidden: document.getElementById("reindexBtn").hidden
})`);
if (employeeHome.role !== "员工" || employeeHome.docsButton !== "查看资料" || !employeeHome.reindexHidden) {
  throw new Error(`Employee home permissions check failed: ${JSON.stringify(employeeHome)}`);
}
await newChat();
await openDocsAndWait();
const employeeLibrary = await evaluate(`({
  rows: document.querySelectorAll("#docsList .doc-row").length,
  uploadHidden: document.getElementById("uploadZone").hidden,
  reindexHidden: document.getElementById("modalReindexBtn").hidden,
  deleteButtons: document.querySelectorAll("#docsList .doc-delete").length,
  readOnlyHidden: document.getElementById("docsReadOnlyNote").hidden,
  readOnlyText: document.getElementById("docsReadOnlyNote").innerText
})`);
if (!employeeLibrary.uploadHidden || !employeeLibrary.reindexHidden || employeeLibrary.deleteButtons !== 0 || employeeLibrary.readOnlyHidden) {
  throw new Error(`Employee library permissions check failed: ${JSON.stringify(employeeLibrary)}`);
}
await screenshot("ui-employee-library.png");
await evaluate(`(() => {
  const button = [...document.querySelectorAll("#docsList .doc-open")]
    .find((node) => node.innerText.includes("员工假期与考勤制度"));
  if (!button) throw new Error("leave policy document not found in employee library");
  button.click();
  return true;
})()`);
await waitFor(`!document.getElementById("docReaderView").hidden && document.querySelectorAll("#docReaderChunks .reader-chunk").length > 0`);
const employeeReader = await evaluate(`({
  title: document.getElementById("docReaderTitle").innerText,
  chunks: document.querySelectorAll("#docReaderChunks .reader-chunk").length,
  hasFullText: document.getElementById("docReaderChunks").innerText.includes("员工入职满一年但不满十年")
})`);
if (!employeeReader.hasFullText) throw new Error(`Employee document reader check failed: ${JSON.stringify(employeeReader)}`);
await screenshot("ui-employee-document.png");
await evaluate(`document.getElementById("docReaderBack").click(); true`);
await waitFor(`!document.getElementById("docsListView").hidden`);
await evaluate(`document.querySelector("#docsModal .modal-head [data-close-modal]").click(); true`);
await waitFor(`document.getElementById("docsModal").hidden`);

const forbiddenReindex = await evaluate(`(async () => {
  const response = await fetch("/api/reindex", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ force: true })
  });
  return { status: response.status, body: await response.json() };
})()`);
if (forbiddenReindex.status !== 403) {
  throw new Error(`Employee should be forbidden from reindexing: ${JSON.stringify(forbiddenReindex)}`);
}

await newChat();
await ask("你好！");
const employeeChat = await answerInfo();
if (!employeeChat.answer.trim() || employeeChat.answer.includes("没有足够依据")) {
  throw new Error(`Employee chat check failed: ${JSON.stringify(employeeChat)}`);
}

// ------------------------------------------- question collection loop
const ticketQuestion = "公司允许带宠物上班吗？";
const managerAnswerText = "目前不允许带宠物上班，导盲犬等工作犬按行政流程单独申请。";
await newChat();
await ask(ticketQuestion);
const ticketNotice = await waitFor(
  `document.querySelector(".message.assistant .ticket-notice")?.innerText || ""`,
  15000,
);
if (!ticketNotice.includes("已转给经理")) {
  throw new Error(`Ticket notice check failed: ${JSON.stringify(ticketNotice)}`);
}
await evaluate(`document.getElementById("questionsBtn").click(); true`);
await waitFor(`!document.getElementById("questionsModal").hidden && document.querySelectorAll("#questionsBody .q-card").length > 0`, 15000);
const employeePending = await evaluate(`({
  title: document.getElementById("questionsTitle").innerText,
  text: document.getElementById("questionsBody").innerText
})`);
if (!employeePending.text.includes(ticketQuestion) || !employeePending.text.includes("已转给经理")) {
  throw new Error(`Employee pending question view failed: ${JSON.stringify(employeePending)}`);
}
await evaluate(`document.querySelector("#questionsModal .modal-head [data-close-modal]").click(); true`);
await waitFor(`document.getElementById("questionsModal").hidden`);

await logout();
await loginAs("manager");
await evaluate(`document.getElementById("questionsBtn").click(); true`);
await waitFor(`!document.getElementById("questionsModal").hidden && document.querySelectorAll("#questionsBody .q-card").length > 0`, 15000);
const questionBoard = await evaluate(`({
  title: document.getElementById("questionsTitle").innerText,
  text: document.getElementById("questionsBody").innerText,
  pendingCards: document.querySelectorAll("#questionsBody .q-answer-input").length
})`);
if (!questionBoard.text.includes(ticketQuestion) || !questionBoard.text.includes("已转给经理") || questionBoard.pendingCards < 1) {
  throw new Error(`Question board pending view failed: ${JSON.stringify(questionBoard)}`);
}
await screenshot("ui-question-board.png");
await evaluate(`(() => {
  const card = [...document.querySelectorAll("#questionsBody .q-card")]
    .find((node) => node.querySelector(".q-question")?.innerText.includes(${JSON.stringify(ticketQuestion)}));
  if (!card) throw new Error("pending question card not found");
  const input = card.querySelector(".q-answer-input");
  input.value = ${JSON.stringify(managerAnswerText)};
  input.dispatchEvent(new Event("input", { bubbles: true }));
  card.querySelector('[data-question-action="answer"]').click();
  return true;
})()`);
await waitFor(
  `(() => {
    const cards = [...document.querySelectorAll("#questionsBody .q-card.is-answered")];
    return cards.some((node) => node.innerText.includes("宠物") && node.innerText.includes("导盲犬"));
  })()`,
  20000,
);
const questionAnswered = await evaluate(`({
  text: document.getElementById("questionsBody").innerText,
  pendingInputs: document.querySelectorAll("#questionsBody .q-answer-input").length
})`);
if (!questionAnswered.text.includes(managerAnswerText)) {
  throw new Error(`Question answer view failed: ${JSON.stringify(questionAnswered)}`);
}
await evaluate(`document.querySelector("#questionsModal .modal-head [data-close-modal]").click(); true`);
await waitFor(`document.getElementById("questionsModal").hidden`);

await logout();
await loginAs("employee");
await evaluate(`document.getElementById("questionsBtn").click(); true`);
await waitFor(`!document.getElementById("questionsModal").hidden && document.querySelectorAll("#questionsBody .q-card").length > 0`, 15000);
const employeeAnswered = await evaluate(`({
  title: document.getElementById("questionsTitle").innerText,
  text: document.getElementById("questionsBody").innerText
})`);
if (!employeeAnswered.text.includes(ticketQuestion) || !employeeAnswered.text.includes(managerAnswerText) || !employeeAnswered.text.includes("已回复")) {
  throw new Error(`Employee answered question view failed: ${JSON.stringify(employeeAnswered)}`);
}
await screenshot("ui-my-questions.png");
await evaluate(`document.querySelector("#questionsModal .modal-head [data-close-modal]").click(); true`);
await waitFor(`document.getElementById("questionsModal").hidden`);

// ------------------------------------------------------------- mobile view
await send("Emulation.setDeviceMetricsOverride", {
  width: 390,
  height: 844,
  deviceScaleFactor: 1,
  mobile: true,
});
await send("Page.navigate", { url: `${baseUrl}/` });
await waitFor(`document.readyState === "complete" && Boolean(document.getElementById("app"))`);
await waitFor(`!document.getElementById("app").hidden && document.getElementById("docCount").textContent.trim() === "12"`, 20000);
await newChat();
const mobile = await evaluate(`({
  width: window.innerWidth,
  height: window.innerHeight,
  scrollWidth: document.documentElement.scrollWidth,
  sidebarTransform: getComputedStyle(document.getElementById("sidebar")).transform,
  inspectorOpen: document.getElementById("app").classList.contains("inspector-open"),
  role: document.getElementById("userRole").innerText,
  promptCards: document.querySelectorAll(".prompt-card").length
})`);
if (mobile.scrollWidth > mobile.width + 1) {
  throw new Error(`Mobile layout overflows horizontally: ${JSON.stringify(mobile)}`);
}
await screenshot("ui-mobile.png");

const result = {
  baseUrl,
  login,
  manager: {
    home: managerHome,
    landing: home,
    rag,
    citationFlash,
    tool,
    chat,
    paraphrase,
    refusal,
    library,
    reader: managerReader,
    questionBoard,
    questionAnswered,
  },
  employee: {
    home: employeeHome,
    library: employeeLibrary,
    reader: employeeReader,
    forbiddenReindex,
    chat: employeeChat,
    ticketNotice,
    pendingQuestion: employeePending,
    answeredQuestion: employeeAnswered,
  },
  mobile,
  pageErrors,
  screenshots,
};
await writeFile(path.join(outDir, "ui-smoke-result.json"), JSON.stringify(result, null, 2) + "\n", "utf8");
console.log(JSON.stringify(result, null, 2));
socket.close();
