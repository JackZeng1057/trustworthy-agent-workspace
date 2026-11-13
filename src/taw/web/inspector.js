// Right-hand drawer: details of one run, read from its events.
import { api } from "./api.js";
import { $, button, el, icon, percent, STATUS, tokens } from "./dom.js";
import { emit, state } from "./state.js";

let shownTask = null;

export function isOpen() {
  return !$("drawer").hidden;
}

export function closeInspector() {
  $("drawer").hidden = true;
  shownTask = null;
}

export async function openInspector(taskId) {
  const drawer = $("drawer");
  shownTask = taskId;
  drawer.hidden = false;
  drawer.replaceChildren(head("加载中…"), el("div", "drawer-body"));
  let data;
  try {
    data = await api(`/ui/tasks/${taskId}/inspect`);
  } catch (error) {
    drawer.replaceChildren(head("打不开"), body([el("p", "muted", error.message)]));
    return;
  }
  if (shownTask !== taskId) return;
  drawer.replaceChildren(head(STATUS[data.status] || data.status), body([
    tools(data),
    metrics(data),
    el("p", "muted mono", `任务 ${data.task_id}`),
  ]));
}

export function refreshInspector(taskId) {
  if (isOpen() && shownTask === taskId) openInspector(taskId);
}

function head(status) {
  const box = el("div", "drawer-head");
  const title = el("div");
  title.append(el("h2", "", "运行详情"), el("small", "", status));
  box.append(title, button("icon-btn", icon("close"), () => { closeInspector(); emit("chrome"); }, "关闭运行详情"));
  return box;
}

function body(children) {
  const box = el("div", "drawer-body");
  box.append(...children);
  return box;
}

function tools(data) {
  const section = el("div", "section");
  section.append(el("h3", "", "工具"));
  const used = Object.entries(data.tools_used);
  const usedChips = el("div", "chips");
  for (const [name, count] of used) usedChips.append(el("span", "chip", count > 1 ? `${name} ×${count}` : name));
  section.append(el("p", "muted", used.length ? "本次用到：" : "本次没有调用工具，直接回答。"));
  if (used.length) section.append(usedChips);
  const offered = el("div", "chips");
  for (const name of data.offered_tools) offered.append(el("span", "chip plain", name));
  section.append(el("p", "muted", `可用 ${data.offered_tools.length} 个：`), offered);
  return section;
}

function metric(k, v, note) {
  const box = el("div", "metric");
  box.append(el("div", "k", k), el("div", "v", v));
  if (note) box.append(el("div", "note", note));
  return box;
}

// Why this model ran the task, in a few words.
function routingNote(routing) {
  if (!routing || routing.candidates < 2) return "";
  if (routing.adaptive) return `实测战绩改变了选择（规则原本选 ${routing.shadow_model}）`;
  return routing.explanation.includes("user preference") ? "你固定的" : `从 ${routing.candidates} 个里自动选的`;
}

function metrics(data) {
  const c = data.counters || {};
  const grid = el("div", "metrics");
  const share = data.context.limit ? percent(data.context.last_input_tokens, data.context.limit) : "—";
  grid.append(
    metric("模型", data.model || state.info?.model || "—", routingNote(data.routing)),
    metric("模型调用", String(c.model_calls ?? 0)),
    metric("输入 Token", tokens(c.input_tokens), "所有调用合计"),
    metric("输出 Token", tokens(c.output_tokens)),
    metric("缓存命中 Token", tokens(c.cached_input_tokens)),
    metric("缓存命中率", percent(c.cached_input_tokens, c.input_tokens), "命中部分便宜很多"),
    metric("工具调用", String(c.tool_calls ?? 0), data.failed_tools ? `${data.failed_tools} 次失败` : "没有失败"),
    metric("上下文占比", share, `最后一次 ${tokens(data.context.last_input_tokens)} / ${tokens(data.context.limit)}`),
    metric("带上的前文", `${data.history_turns} 轮`, "只带问题和回答"),
    metric("带上的记忆", `${data.recalled_memories ?? 0} 条`, "你批准过的"),
    metric("收起旧结果", String(data.cleared_results), `${data.compactions} 次整理`),
    metric("用时", data.seconds ? `${data.seconds} 秒` : "—"),
    metric("工作区", data.workspace ? data.workspace.split("/").pop() : "不使用"),
  );
  return grid;
}
