// Page state shared by the views, and a tiny event bus so views do not import each other.

export const state = {
  info: null,            // GET /ui/info
  conversations: [],     // GET /ui/conversations (newest first)
  route: { page: "chat", id: null },
  current: null,         // the open conversation, with its items
  workspace: null,       // workspace chosen for the next new conversation ("" = none)
  busy: false,           // a question is being sent, running or waiting for an approval
  waiting: false,        // the open conversation is waiting for the person to approve a change
  model: null,           // model fixed for the next question; "" lets the router choose
  memory: null,          // whether the next question recalls notes and may propose new ones
  skills: null,          // whether the next question starts with fitting skills and may propose
  files: [],             // attachments for the next question: [{name, sha256, kind, size}]
  mode: "general",       // work mode of the next question: general | work | research | docs
  autonomy: null,        // what the next question may do to files: observe | propose | execute_safe
  expanded: new Set(),   // projects showing all their conversations
  online: true,
};

const listeners = new Map();

export function on(name, handler) {
  if (!listeners.has(name)) listeners.set(name, []);
  listeners.get(name).push(handler);
}

export function emit(name, data) {
  for (const handler of listeners.get(name) || []) handler(data);
}

export const PAGES = {
  chat: "对话",
  tools: "工具与诊断",
  files: "项目文件",
  actions: "文件操作",
  memory: "记忆",
  skills: "技能",
  mcp: "MCP 服务",
  safety: "能力与安全",
  provider: "Provider 配置",
};

export function go(page, id = null) {
  const hash = page === "chat" ? (id ? `#/c/${id}` : "#/") : `#/${page}`;
  if (location.hash !== hash) location.hash = hash;
  else emit("route");
}

export function parseRoute() {
  const [, page = "", id = null] = location.hash.replace(/^#/, "").split("/");
  if (page === "c" && /^[0-9a-f-]{36}$/.test(id || "")) return { page: "chat", id };
  return { page: PAGES[page] ? page : "chat", id: null };
}
