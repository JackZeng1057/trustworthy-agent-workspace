// Left sidebar: new task, search, navigation, conversations grouped by project.
import { api } from "./api.js";
import { $, button, el, folderName, icon, STATUS } from "./dom.js";
import { emit, go, state } from "./state.js";

const SHOWN = 5;
const NAV = [["chat", "chat", "对话"], ["tools", "tools", "工具与诊断"], ["files", "folder", "项目文件"],
  ["actions", "file", "文件操作"], ["memory", "history", "记忆"], ["skills", "spark", "技能"]];
const SETTINGS = [["mcp", "plug", "MCP 服务"], ["safety", "shield", "能力与安全"], ["provider", "settings", "Provider 配置"]];

export function renderSidebar() {
  const side = $("sidebar");
  side.replaceChildren(brand(), actions(), navGroup(NAV), projects(), navGroup(SETTINGS), foot());
}

function brand() {
  const box = el("div", "brand");
  const mark = el("div", "brand-mark");
  mark.append(icon("chat", 15));
  const name = el("div");
  name.append(el("div", "brand-name", "TAW-Py"), el("div", "brand-sub", "Workspace"));
  box.append(mark, name, button("icon-btn", icon("sidebar"), () => emit("toggle-sidebar"), "收起侧边栏"));
  return box;
}

function navItem(iconName, label, onClick, extra) {
  const item = button("nav-item", [icon(iconName), el("span", "label", label)], onClick);
  if (extra) item.append(extra);
  return item;
}

function actions() {
  const group = el("div", "side-group");
  const fresh = navItem("compose", "新任务", () => { emit("close-sidebar"); go("chat"); emit("new-task"); });
  fresh.classList.add("primary-nav");
  const search = navItem("search", "搜索任务", () => emit("open-search"), el("span", "kbd", "⌘ K"));
  group.append(fresh, search);
  return group;
}

function navGroup(entries) {
  const group = el("div", "side-group");
  for (const [page, iconName, label] of entries) {
    const item = navItem(iconName, label, () => { emit("close-sidebar"); go(page); });
    const active = state.route.page === page && !(page === "chat" && state.route.id);
    if (active) item.classList.add("active");
    group.append(item);
  }
  return group;
}

function projects() {
  const box = el("div", "projects");
  const head = el("div", "projects-head");
  head.append(el("span", "", "项目"), button("icon-btn", icon("refresh", 14), () => emit("refresh-conversations"), "刷新"));
  box.append(head);
  if (!state.conversations.length) box.append(el("p", "none", "还没有对话。问第一个问题吧。"));
  const groups = new Map();
  for (const c of state.conversations) {
    const key = c.workspace || "";
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(c);
  }
  for (const [workspace, items] of groups) box.append(project(workspace, items));
  return box;
}

function project(workspace, items) {
  const box = el("div", "project");
  const name = el("div", "project-name");
  name.title = workspace || "不使用工作区";
  name.append(icon("folder"), el("span", "", folderName(workspace)));
  box.append(name);
  const all = state.expanded.has(workspace);
  for (const c of all ? items : items.slice(0, SHOWN)) box.append(conversation(c));
  if (items.length > SHOWN) {
    const label = all ? "收起" : `展开显示 ${items.length - SHOWN}`;
    box.append(button("show-more", label, () => {
      if (all) state.expanded.delete(workspace); else state.expanded.add(workspace);
      renderSidebar();
    }));
  }
  return box;
}

function conversation(c) {
  const row = el("div", "conv");
  if (state.route.id === c.id) row.classList.add("active");
  const open = button("open", c.title, () => { emit("close-sidebar"); go("chat", c.id); });
  open.title = `${c.title}（${STATUS[c.status] || c.status} · ${c.turns} 问）`;
  const dot = el("span", `dot ${c.status}`);
  dot.title = STATUS[c.status] || c.status;
  const more = button("icon-btn more", icon("more"), (event) => { event.stopPropagation(); toggleMenu(row, c); }, "更多操作");
  row.append(open, dot, more);
  return row;
}

function toggleMenu(row, c) {
  const existing = row.querySelector(".menu");
  document.querySelectorAll(".conv .menu").forEach((m) => { m.parentElement.classList.remove("menu-open"); m.remove(); });
  if (existing) return;
  const menu = el("div", "menu");
  menu.append(
    button("", "重命名", () => startRename(row, c)),
    button("danger", "从列表删除", () => remove(c)),
  );
  row.classList.add("menu-open");
  row.append(menu);
}

function startRename(row, c) {
  const input = el("input");
  input.value = c.title;
  input.maxLength = 200;
  row.replaceChildren(input);
  input.focus();
  input.select();
  let done = false;
  const finish = async (save) => {
    if (done) return;
    done = true;
    const title = input.value.trim();
    if (save && title && title !== c.title) {
      await api(`/ui/conversations/${c.id}`, { method: "PATCH", body: JSON.stringify({ title }) }).catch(() => {});
    }
    emit("refresh-conversations");
  };
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.isComposing) finish(true);
    if (event.key === "Escape") finish(false);
  });
  input.addEventListener("blur", () => finish(true));
}

async function remove(c) {
  const sure = window.confirm(`把「${c.title}」从列表删除？\n问答记录仍保留在本机事件库里，只是不再显示。`);
  if (!sure) return;
  await api(`/ui/conversations/${c.id}`, { method: "DELETE" }).catch(() => {});
  if (state.route.id === c.id) go("chat");
  emit("refresh-conversations");
}

function foot() {
  const box = el("div", "side-foot");
  const avatar = el("div", "avatar");
  avatar.append(icon("monitor"));
  const text = el("div");
  text.append(el("div", "", "本地工作空间"), el("small", "", `TAW-Py ${state.info?.version || ""}`));
  box.append(avatar, text);
  return box;
}

document.addEventListener("click", () => {
  document.querySelectorAll(".conv .menu").forEach((m) => { m.parentElement.classList.remove("menu-open"); m.remove(); });
});
