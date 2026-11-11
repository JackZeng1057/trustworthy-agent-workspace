// Entry point: loads facts and conversations, routes by URL hash, draws the top and
// status bars, and wires the search box and the sidebar toggles.
import { api, Unauthorized, wireGate } from "./api.js";
import { $, button, el, folderName, icon } from "./dom.js";
import { renderActions } from "./actions.js";
import { renderMemory } from "./memory.js";
import { renderSkills } from "./skills.js";
import { focusComposer, renderChat } from "./chat.js";
import { renderFiles } from "./files.js";
import { closeInspector, isOpen, openInspector, refreshInspector } from "./inspector.js";
import { renderSafety, renderTools } from "./pages.js";
import { renderMcp, renderProvider } from "./settings.js";
import { renderSidebar } from "./sidebar.js";
import { go, on, PAGES, parseRoute, state } from "./state.js";

const VIEWS = { chat: renderChat, tools: renderTools, files: renderFiles, actions: renderActions,
  memory: renderMemory, skills: renderSkills, mcp: renderMcp, safety: renderSafety, provider: renderProvider };
const narrow = () => window.matchMedia("(max-width: 760px)").matches;

async function boot() {
  try {
    state.info = await api("/ui/info");
  } catch (error) {
    if (!(error instanceof Unauthorized)) offline(error);
    return;
  }
  await refreshConversations();
  route();
}

function offline(error) {
  state.online = false;
  renderChrome();
  $("view").replaceChildren(el("p", "problem page", `连不上 TAW-Py 服务：${error.message}`));
}

async function refreshConversations() {
  try {
    state.conversations = await api("/ui/conversations");
    state.online = true;
    const fresh = state.conversations.find((c) => c.id === state.current?.id);
    if (fresh) state.current.title = fresh.title; // renamed from the sidebar
  } catch {
    state.online = false;
  }
  renderSidebar();
  renderChrome();
}

async function route() {
  state.route = parseRoute();
  if (state.route.page !== "chat") closeInspector();
  if (state.route.page !== "chat" || !state.route.id) state.current = null;
  renderSidebar();
  renderChrome();
  try {
    await VIEWS[state.route.page]();
  } catch (error) {
    if (!(error instanceof Unauthorized)) $("view").replaceChildren(el("p", "problem page", `出错了：${error.message}`));
  }
}

function crumbs() {
  const box = el("div", "crumbs");
  const chat = state.route.page === "chat";
  const workspace = state.current ? state.current.workspace : state.workspace ?? state.info?.workspaces?.[0];
  const title = chat ? (state.current?.title || "新任务") : PAGES[state.route.page];
  const place = el("span", "place", chat ? folderName(workspace) : "TAW-Py");
  if (chat && workspace) place.title = workspace;
  const titleNode = el("span", "title", title);
  titleNode.title = title;
  box.append(icon("folder"), place, el("span", "sep", "/"), titleNode);
  return box;
}

function renderChrome() {
  const shell = $("shell");
  const top = $("topbar");
  const showToggle = narrow() || shell.classList.contains("collapsed");
  const toggle = button("icon-btn", icon("sidebar"), () => toggleSidebar(), "展开侧边栏");
  toggle.hidden = !showToggle;
  const conn = el("span", "conn");
  conn.append(el("span", `dot ${state.online ? "ok" : "bad"}`), el("span", "label", state.online ? "已连接" : "连不上"));
  const lastTask = state.current?.items.at(-1)?.task_id;
  const panel = button(`icon-btn${isOpen() ? " on" : ""}`, icon("panel"), () => toggleInspector(lastTask), "运行详情");
  panel.disabled = !lastTask;
  top.replaceChildren(toggle, crumbs(), conn, panel);
  const status = $("statusbar");
  const where = el("span");
  const workspace = state.current?.workspace ?? state.workspace;
  where.append(icon("monitor", 12), `本地工作空间 · ${folderName(workspace)}`);
  const ready = el("span");
  const label = !state.online ? "连不上服务" : state.waiting ? "等你批准" : state.busy ? "正在运行" : "准备就绪";
  ready.append(label, el("span", `dot ${!state.online ? "bad" : state.busy ? "running" : "ok"}`));
  status.replaceChildren(where, ready);
}

function toggleSidebar() {
  const shell = $("shell");
  if (narrow()) shell.classList.toggle("side-open");
  else shell.classList.toggle("collapsed");
  renderChrome();
}

function toggleInspector(taskId) {
  if (isOpen()) closeInspector();
  else if (taskId) openInspector(taskId);
  renderChrome();
}

function openSearch() {
  const overlay = $("search");
  const input = $("search-input");
  overlay.hidden = false;
  input.value = "";
  showResults("");
  input.focus();
}

function showResults(query) {
  const list = $("search-results");
  const needle = query.trim().toLowerCase();
  const found = state.conversations.filter((c) => c.title.toLowerCase().includes(needle)).slice(0, 20);
  list.replaceChildren(...found.map((c) => {
    const item = el("li");
    item.append(button("", [el("span", `dot ${c.status}`), el("span", "", c.title)], () => pick(c.id)));
    return item;
  }));
  if (!found.length) list.append(el("li", "empty-hint", needle ? "没有匹配的任务" : "还没有任务"));
}

function pick(id) {
  $("search").hidden = true;
  go("chat", id);
}

function wire() {
  wireGate(boot);
  window.addEventListener("hashchange", route);
  window.addEventListener("resize", renderChrome);
  $("scrim").addEventListener("click", () => $("shell").classList.remove("side-open"));
  $("search-input").addEventListener("input", (event) => showResults(event.target.value));
  $("search-input").addEventListener("keydown", (event) => {
    const first = $("search-results").querySelector("button");
    if (event.key === "Enter" && !event.isComposing && first) first.click();
  });
  $("search").addEventListener("click", (event) => { if (event.target.id === "search") $("search").hidden = true; });
  document.addEventListener("keydown", (event) => {
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") { event.preventDefault(); openSearch(); }
    if (event.key === "Escape") { $("search").hidden = true; if (isOpen()) { closeInspector(); renderChrome(); } }
  });
  on("toggle-sidebar", toggleSidebar);
  on("close-sidebar", () => $("shell").classList.remove("side-open"));
  on("open-search", openSearch);
  on("refresh-conversations", refreshConversations);
  on("inspect", (id) => { openInspector(id).then(renderChrome); renderChrome(); });
  on("task-finished", (id) => { refreshInspector(id); renderChrome(); });
  on("chrome", renderChrome);
  on("route", route);
  on("new-task", () => setTimeout(focusComposer, 0));
}

wire();
boot();
