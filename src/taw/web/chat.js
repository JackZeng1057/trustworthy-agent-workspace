// The conversation view: welcome or turns, live execution trace, answers, resume.
import { approvalCards } from "./actions.js";
import { api, post } from "./api.js";
import { $, button, el, folderName, icon, percent, STATUS, tokens } from "./dom.js";
import { composer } from "./composer.js";
import { renderMarkdown } from "./markdown.js";
import { memoryCards } from "./memory.js";
import { skillCards } from "./skills.js";
import { takeFiles } from "./attach.js";
import { emit, go, state } from "./state.js";
import { followStream } from "./stream.js";
import { traceCard } from "./trace.js";

const POLL_MS = 600;
const STARTERS = [
  ["code", "了解项目", "概括这个工作区：有哪些文件，各自讲什么？"],
  ["search", "查找信息", "在工作区里查找："],
  ["check", "统计数量", "统计某个文件里含某段文字的行数："],
];
const ACTIVE = new Set(["running", "awaiting_approval"]); // no new question meanwhile
let generation = 0; // bumps on every render, so pollers of a previous view stop
let box = null;

export async function renderChat() {
  const gen = ++generation;
  state.current = null;
  if (state.route.id) {
    try {
      state.current = await api(`/ui/conversations/${state.route.id}`);
    } catch (error) {
      if (gen === generation) $("view").replaceChildren(el("p", "problem page", `打不开这个对话：${error.message}`));
      return;
    }
    if (gen !== generation) return;
  }
  state.busy = Boolean(state.current?.items.some((item) => ACTIVE.has(item.status)));
  state.waiting = Boolean(state.current?.items.some((item) => item.status === "awaiting_approval"));
  const inner = el("div", "chat-inner");
  box = composer(state.current, (question) => ask(question, inner));
  const scroll = el("div", "chat-scroll");
  scroll.append(inner);
  const page = el("div", "chat");
  page.append(scroll);
  if (state.current) {
    inner.append(...state.current.items.map((item) => turn(item, gen)));
    const dock = el("div", "composer-dock");
    dock.append(box, el("div", "hint", "Enter 发送 · Shift+Enter 换行 · 同一个对话里会带上前面的问答"));
    page.append(dock);
  } else {
    inner.append(welcome(), box, starters(), el("div", "hint", "Enter 发送 · Shift+Enter 换行"));
  }
  $("view").replaceChildren(page);
  emit("chrome");
  scrollDown(true);
  box.focusText();
}

function welcome() {
  const head = el("div", "welcome");
  const spark = el("div", "spark");
  spark.append(icon("spark", 26));
  const where = state.workspace === "" ? "不使用工作区时" : `在 ${folderName(state.workspace ?? state.info?.workspaces?.[0])} 中`;
  head.append(spark, el("h1", "", "今天，想完成什么？"), el("p", "", `${where}，开始你的下一个任务。`));
  return head;
}

function starters() {
  const row = el("div", "starters");
  for (const [iconName, label, text] of STARTERS) row.append(button("", [icon(iconName, 14), label], () => box.fill(text)));
  return row;
}

async function ask(question, inner) {
  const gen = generation;
  state.busy = true;
  box.refresh();
  emit("chrome");
  const files = state.files.map(({ name, kind }) => ({ name, kind }));
  const item = { question, attachments: files, status: "running", steps: [], last: 0, started: Date.now() / 1000 };
  const pending = turn(item, gen);
  inner.append(pending);
  scrollDown(true);
  try {
    const body = state.current
      ? { objective: question, conversation_id: state.current.id }
      : { objective: question, workspace: state.workspace || null };
    Object.assign(body, { autonomy: state.autonomy, memory: state.memory, model: state.model || null,
      skills: state.skills, mode: state.mode, attachments: takeFiles() });
    const created = await post("/ui/conversations/ask", body);
    box?.refresh(); // the attachments went with it: clear their chips
    emit("refresh-conversations");
    if (!state.current) { go("chat", created.conversation_id); return; }
    if (gen === generation) pending.replaceWith(turn({ ...item, task_id: created.task_id }, gen));
  } catch (error) {
    state.busy = false;
    box.refresh();
    pending.replaceWith(turn({ ...item, status: "failed", error: `没能开始：${error.message}` }, gen));
  }
}

function turn(item, gen) {
  const node = el("article", "turn");
  const reply = el("div", "reply");
  const avatar = el("div", "avatar-bot");
  avatar.append(icon("chat", 14));
  const body = el("div", "reply-body");
  const trace = traceCard(item);
  const answer = el("div", "answer");
  const foot = el("div", "turn-foot");
  body.append(trace.node, answer, foot);
  reply.append(avatar, body);
  const ask = el("div", "ask", item.question);
  if (item.attachments?.length) {
    ask.append(el("div", "ask-files", item.attachments.map((a) => `${a.kind === "image" ? "🖼" : "📄"} ${a.name}`).join("  ")));
  }
  node.append(ask, reply);
  if (item.status === "running") {
    if (item.task_id) follow(item, trace, node, gen, answer);
  } else {
    fill(item, answer, foot, node, gen);
  }
  return node;
}

// A running task: the server pushes steps and answer text; polling is the fallback.
async function follow(item, trace, node, gen, answer) {
  const draft = el("div", "draft");
  const onMessage = (data) => {
    item.last = data.last;
    trace.add(data.steps);
    if (data.draft.reset) draft.textContent = "";
    if (data.draft.text) { draft.textContent += data.draft.text; if (!draft.isConnected) answer.append(draft); }
    if (data.steps.length || data.draft.text) scrollDown();
  };
  try {
    const task = await followStream(item.task_id, item.last, onMessage, () => gen === generation);
    if (task) { settle(item, task, node, gen); return; }
  } catch { /* no stream (older server, proxy): fall through to polling */ }
  while (gen === generation) {
    let data;
    try {
      data = await api(`/ui/tasks/${item.task_id}/steps?after=${item.last}`);
    } catch {
      await sleep(POLL_MS * 3);
      continue;
    }
    if (gen !== generation) return;
    item.last = data.last;
    trace.add(data.steps);
    if (data.steps.length) scrollDown();
    if (data.task.status !== "running") { settle(item, data.task, node, gen); return; }
    await sleep(POLL_MS);
  }
}

// The task stopped running: redraw the turn with its answer (or what it waits for).
function settle(item, task, node, gen) {
  if (gen !== generation) return;
  node.replaceWith(turn({ ...item, ...task, steps: item.steps }, gen));
  state.busy = ACTIVE.has(task.status);
  state.waiting = task.status === "awaiting_approval";
  box?.refresh();
  emit("refresh-conversations");
  emit("task-finished", item.task_id);
  scrollDown();
}

function fill(item, answer, foot, node, gen) {
  if (item.status === "completed") answer.append(renderMarkdown(item.answer || ""));
  else if (item.status === "awaiting_approval") awaitDecision(item, answer, node, gen);
  else if (item.status === "interrupted") answer.append(el("p", "problem", "任务被中断了（比如服务重启）。进度已保存，可以从断点继续。"));
  else answer.append(el("p", "problem", item.error || "失败了，没有给出原因。"));
  if (item.check && item.status !== "running") { // output and citation checks (agent.md 5.11)
    const line = el("p", `check-line ${item.check.kind}`, item.check.text);
    line.title = "自动核对：输出条件逐字检查；引用的文件、行号、原文和本次是否读过";
    answer.append(line);
  }
  if (item.steps.some((s) => s.text.startsWith("提议记住"))) { // notes waiting for a yes or no
    memoryCards(item.task_id).then((cards) => { answer.append(cards); scrollDown(); }, () => {});
  }
  if (item.steps.some((s) => s.text.startsWith("提议技能"))) { // skills waiting for a yes or no
    skillCards(item.task_id).then((cards) => { answer.append(cards); scrollDown(); }, () => {});
  }
  if (item.status === "interrupted") {
    const again = button("ghost warn", [icon("history", 13), "从断点继续"], () => resume(item, node, gen));
    foot.append(again);
  }
  if (item.task_id) {
    foot.append(button("ghost", ["查看运行详情", icon("chevron", 13)], () => emit("inspect", item.task_id)));
  }
  const c = item.counters || {};
  if (item.status === "completed" && item.task_id) foot.append(verdict(item.task_id));
  if (c.model_calls) {
    const span = item.steps.length > 1 ? item.steps.at(-1).at - item.steps[0].at : 0;
    const seconds = span > 0 ? ` · ${span.toFixed(1)} 秒` : "";
    foot.append(el("span", "", `${STATUS[item.status] || item.status} · 模型 ${c.model_calls} 次 · 工具 ${c.tool_calls} 次`
      + ` · 输入 ${tokens(c.input_tokens)} · 缓存命中 ${percent(c.cached_input_tokens, c.input_tokens)}${seconds}`));
  }
}

// Waiting for the person: show each proposal; once the task carries on, follow it again.
function awaitDecision(item, answer, node, gen) {
  const running = () => {
    state.waiting = false;
    emit("chrome");
    if (gen === generation) node.replaceWith(turn({ ...item, status: "running" }, gen));
  };
  approvalCards(item.task_id, running).then(
    (cards) => { answer.append(cards); scrollDown(); },
    (error) => answer.append(el("p", "problem", `读不到待批准的修改：${error.message}`)),
  );
}

// The person's verdict on an answer; it becomes evidence for choosing models later.
function verdict(taskId) {
  const box = el("span", "verdict");
  const send = async (good) => {
    try {
      await post(`/tasks/${taskId}/feedback`, { good });
      box.replaceChildren(el("span", "", good ? "已记为答得好" : "已记为答得不好"));
    } catch (error) {
      box.replaceChildren(el("span", "", `没记上：${error.message}`));
    }
  };
  box.append(button("ghost", "答得好", () => send(true), "这个回答答得好（会影响以后自动选模型）"),
    button("ghost", "不好", () => send(false), "这个回答答得不好（会影响以后自动选模型）"));
  return box;
}

async function resume(item, node, gen) {
  if (state.busy && item.status !== "awaiting_approval") return;
  state.busy = true;
  box?.refresh();
  try {
    await post(`/tasks/${item.task_id}/resume`);
    node.replaceWith(turn({ ...item, status: "running" }, gen));
  } catch (error) {
    state.busy = false;
    box?.refresh();
    window.alert(`没能继续：${error.message}`);
  }
}

function scrollDown(force = false) {
  const view = $("view");
  if (force || view.scrollHeight - view.scrollTop - view.clientHeight < 200) view.scrollTop = view.scrollHeight;
}

const sleep = (ms) => new Promise((done) => setTimeout(done, ms));

export function focusComposer() {
  box?.focusText();
}
