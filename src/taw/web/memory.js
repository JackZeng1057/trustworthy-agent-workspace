// Memory: the "想记住" cards under an answer, and the "记忆" page (add, review, forget).
// An approval sends back the hash of the text shown, so only that text takes effect.
import { api, post } from "./api.js";
import { $, button, clock, el, folderName } from "./dom.js";
import { state } from "./state.js";

const KINDS = { procedural: "做法", semantic: "知识", episodic: "经历" };
const HOW = "做法每次任务都带上；知识和经历只在和问题相关时带上。";
const STATUS = { active: ["生效中", "green"], superseded: ["已被替换", ""], revoked: ["已忘掉", ""] };

const CLASSES = { public: "公开", internal: "内部", confidential: "机密" };
// Team notes (agent.md 5.22.3) read "团队 finance · 内部".
function where(scope, classification) {
  if (scope.startsWith("team:")) return `团队 ${scope.split("/").pop()} · ${CLASSES[classification] || classification}`;
  if (scope === "user" || scope.startsWith("person:")) return "全局"; // one per person in enterprise mode
  return folderName(scope.replace(/^workspace:/, ""));
}

// The teams the caller belongs to, when enterprise features are on; none otherwise.
async function myTeams() {
  try {
    const status = await api("/enterprise/status");
    return status.enabled && status.you ? status.you.teams : [];
  } catch {
    return [];
  }
}

function decide(proposal, approve) {
  const base = `/memory/proposals/${proposal.id}`;
  return approve ? post(`${base}/approve`, { proposal_hash: proposal.proposal_hash }) : post(`${base}/reject`);
}

// One note the agent wants to keep: the exact text, where it came from, yes or no.
function proposalCard(proposal, onDecided) {
  const card = el("section", "memory-card");
  const head = el("div", "memory-head");
  head.append(el("span", "badge orange", `想记住 · ${KINDS[proposal.kind]} · ${where(proposal.scope, proposal.classification)}`));
  const problem = el("p", "problem");
  const yes = button("primary", "记住", () => act(true));
  const no = button("ghost", "不记", () => act(false));
  const bar = el("div", "approval-actions");
  bar.append(yes, no, el("span", "note", `来源：${proposal.source}。记住后，以后的任务会带上它；随时可以在「记忆」里忘掉。`));
  card.append(head, el("p", "memory-text", proposal.content), bar, problem);
  async function act(approve) {
    yes.disabled = no.disabled = true;
    problem.textContent = "";
    try {
      await decide(proposal, approve);
      onDecided(approve);
    } catch (error) {
      yes.disabled = no.disabled = false;
      problem.textContent = `没有成功：${error.message}`;
    }
  }
  return card;
}

// Cards for what a finished task proposed and nobody decided yet.
export async function memoryCards(taskId) {
  const box = el("div", "approvals");
  const waiting = await api(`/memory/proposals?task_id=${taskId}&status=proposed`);
  for (const proposal of waiting.reverse()) {
    const card = proposalCard(proposal, (kept) => {
      card.replaceWith(el("p", "decided", `${kept ? "已记住" : "没有记"}：${proposal.content}`));
    });
    box.append(card);
  }
  return box;
}

function addForm(refresh) {
  const form = el("form", "memory-form");
  const text = el("textarea");
  text.rows = 2;
  text.maxLength = 500;
  text.placeholder = "比如：回答用中文；测试用 uv run pytest 跑";
  text.setAttribute("aria-label", "要记住的话");
  const kind = el("select");
  kind.setAttribute("aria-label", "类别");
  for (const [value, label] of Object.entries(KINDS)) kind.append(new Option(label, value));
  const place = el("select");
  place.setAttribute("aria-label", "范围");
  place.append(new Option("全局（所有工作区）", ""));
  for (const root of state.info?.workspaces || []) place.append(new Option(`只在 ${folderName(root)}`, root));
  const level = el("select");
  level.setAttribute("aria-label", "密级");
  for (const [value, label] of Object.entries(CLASSES)) level.append(new Option(`密级：${label}`, value));
  level.value = "internal";
  level.hidden = true;
  myTeams().then((teams) => teams.forEach((team) => place.append(new Option(`团队 ${team}（成员可见）`, `team:${team}`))));
  place.addEventListener("change", () => { level.hidden = !place.value.startsWith("team:"); });
  const problem = el("p", "problem");
  const save = button("primary", "记住", null);
  save.type = "submit";
  const bar = el("div", "memory-form-bar");
  bar.append(kind, place, level, save);
  form.append(text, bar, problem);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!text.value.trim()) return;
    problem.textContent = "";
    try {
      const team = place.value.startsWith("team:") ? place.value.slice(5) : null;
      const body = team ? { kind: kind.value, content: text.value.trim(), team, classification: level.value }
        : { kind: kind.value, content: text.value.trim(), workspace: place.value || null };
      await post("/memory", body);
      refresh();
    } catch (error) {
      problem.textContent = `没有记：${error.message}`;
    }
  });
  return form;
}

function memoryRow(memory, refresh) {
  const row = el("li", "action-row");
  const head = el("div", "action-head");
  const what = el("div", "what");
  const [label, tone] = STATUS[memory.status] || [memory.status, ""];
  what.append(el("b", "", memory.content), el("small", "", `${KINDS[memory.kind]} · ${where(memory.scope, memory.classification)} · 来源 ${memory.source}`
    + ` · ${clock(memory.created)} · 被 ${memory.uses} 个任务用过${memory.version > 1 ? ` · 第 ${memory.version} 版` : ""}`));
  head.append(what, el("span", `badge ${tone}`, label));
  if (memory.status === "active") {
    const forget = button("ghost warn", "忘掉", async () => { // second click confirms
      if (!forget.dataset.armed) { forget.dataset.armed = "1"; forget.textContent = "确认忘掉？"; return; }
      await post(`/memory/${memory.id}/revoke`);
      refresh();
    }, "以后的任务不再带上这条");
    head.append(forget);
  }
  row.append(head);
  return row;
}

export async function renderMemory() {
  const refresh = () => renderMemory();
  const box = el("div", "page");
  const waitingList = el("div", "approvals");
  const list = el("ul", "action-list");
  box.append(el("div", "eyebrow", "Governed memory"), el("h1", "", "记忆"),
    el("p", "lead", `Agent 只能提议记住什么，你同意了才生效。${HOW}`),
    addForm(refresh), el("h2", "section-title", "等你决定"), waitingList,
    el("h2", "section-title", "已经记住的"), list);
  $("view").replaceChildren(box);
  const [waiting, memories] = await Promise.all([api("/memory/proposals?status=proposed"), api("/memory")]);
  if (!waiting.length) waitingList.append(el("p", "decided", "没有等你决定的记忆。"));
  for (const proposal of waiting) waitingList.append(proposalCard(proposal, refresh));
  if (!memories.length) list.append(el("li", "empty-hint", "还没有记忆。上面可以自己写一条，或者在对话里让 Agent 提议。"));
  for (const memory of memories) list.append(memoryRow(memory, refresh));
}
