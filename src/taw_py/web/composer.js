// The message box: text, send button, model, and the workspace for a new conversation.
import { button, el, folderName, icon, stored } from "./dom.js";
import { state } from "./state.js";

const MAX_HEIGHT = 240;

// `conversation`: the open one (its workspace is fixed) or null for a new conversation.
export function composer(conversation, onSend) {
  const box = el("form", "composer");
  const text = el("textarea");
  text.rows = 1;
  text.maxLength = 20000;
  text.placeholder = conversation ? "继续追问，或提出新的问题…" : "描述一个任务，或提出任何问题…";
  text.setAttribute("aria-label", "问题");
  const send = button("send", icon("arrow", 16), null, "发送");
  send.type = "submit";
  const grow = () => {
    text.style.height = "auto";
    text.style.height = `${Math.min(text.scrollHeight + 2, MAX_HEIGHT)}px`;
    text.style.overflowY = text.scrollHeight > MAX_HEIGHT ? "auto" : "hidden";
    send.disabled = state.busy || !text.value.trim();
  };
  text.addEventListener("input", grow);
  text.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      box.requestSubmit();
    }
  });
  box.addEventListener("submit", (event) => {
    event.preventDefault();
    const question = text.value.trim();
    if (!question || state.busy) return;
    text.value = "";
    grow();
    onSend(question);
  });
  const bar = el("div", "composer-bar");
  bar.append(modelPicker(), send);
  box.append(text, bar, footer(conversation));
  box.fill = (value) => { text.value = value; grow(); text.focus(); text.setSelectionRange(value.length, value.length); };
  box.focusText = () => text.focus();
  box.refresh = grow;
  grow();
  return box;
}

// One model: just its name. Several: "自动" (the router chooses) or a fixed one.
function modelPicker() {
  const box = el("label", "model");
  const names = state.info?.models || [];
  box.append(icon("spark", 14));
  if (names.length < 2) {
    box.append(el("span", "", state.info?.model || "模型"));
    box.title = "模型在 Provider 配置里设定";
    return box;
  }
  const select = el("select");
  select.setAttribute("aria-label", "模型");
  select.append(new Option("自动选模型", ""));
  for (const name of names) select.append(new Option(name, name));
  if (state.model === null) {
    const remembered = stored("local", "taw-model");
    state.model = names.includes(remembered) ? remembered : "";
  }
  select.value = state.model;
  select.title = "自动：先按硬条件筛选，再按规则和实测战绩打分；也可以固定一个";
  select.addEventListener("change", () => {
    state.model = select.value;
    stored("local", "taw-model", select.value);
  });
  box.append(select);
  return box;
}

function footer(conversation) {
  const foot = el("div", "composer-foot");
  const place = el("label");
  place.append(icon("folder", 14));
  if (conversation) {
    const fixed = el("span", "fixed", folderName(conversation.workspace));
    fixed.title = conversation.workspace || "这个对话不使用工作区";
    place.append(fixed);
  } else {
    place.append(workspaceSelect());
  }
  const hasWorkspace = conversation ? Boolean(conversation.workspace) : true;
  const safety = hasWorkspace ? autonomySelect() : el("span", "badge green", "只读工具");
  const memory = el("label", "memory-toggle");
  const box = el("input");
  box.type = "checkbox";
  if (state.memory === null) state.memory = stored("local", "taw-memory") !== "off";
  box.checked = state.memory;
  box.addEventListener("change", () => {
    state.memory = box.checked;
    stored("local", "taw-memory", box.checked ? "on" : "off");
  });
  memory.append(box, "记忆");
  memory.title = "带上你批准过的记忆，并允许 Agent 提议记住新内容（要你同意才生效）";
  const right = el("span", "right");
  const mcp = state.info?.mcp_tools ? `MCP ${state.info.mcp_tools} 个工具` : "未配置 MCP";
  right.append(icon("plug", 12), `${mcp} · 检索 ${state.info?.search || ""}`);
  foot.append(place, safety, memory, right);
  return foot;
}

const AUTONOMY = [
  ["propose", "修改需批准", "Agent 可以提议改文件；每一处都要你批准才写入"],
  ["execute_safe", "新文件自动", "新建文件直接写入；覆盖已有文件仍要你批准"],
  ["observe", "只读", "只能列出、读取、统计、搜索文件，不能提议修改"],
];

function autonomySelect() {
  const label = el("label", "autonomy");
  const select = el("select");
  select.setAttribute("aria-label", "文件权限");
  for (const [value, text] of AUTONOMY) select.append(new Option(text, value));
  if (!state.autonomy) {
    const remembered = stored("local", "taw-autonomy");
    state.autonomy = AUTONOMY.some(([value]) => value === remembered) ? remembered : "propose";
  }
  select.value = state.autonomy;
  const describe = () => { select.title = AUTONOMY.find(([value]) => value === select.value)[2]; };
  select.addEventListener("change", () => {
    state.autonomy = select.value;
    stored("local", "taw-autonomy", select.value);
    describe();
  });
  describe();
  label.append(icon("shield", 12), select);
  return label;
}

function workspaceSelect() {
  const select = el("select");
  select.setAttribute("aria-label", "工作区");
  const roots = state.info?.workspaces || [];
  for (const root of roots) select.append(new Option(folderName(root), root));
  select.append(new Option("不使用工作区", ""));
  if (state.workspace === null) {
    const remembered = stored("local", "taw-workspace");
    state.workspace = remembered !== null && [...select.options].some((o) => o.value === remembered)
      ? remembered : (roots[0] || "");
  }
  select.value = state.workspace;
  select.title = state.workspace || "不使用工作区";
  select.addEventListener("change", () => {
    state.workspace = select.value;
    select.title = select.value || "不使用工作区";
    stored("local", "taw-workspace", select.value);
  });
  return select;
}
