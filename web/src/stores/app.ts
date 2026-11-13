// Page state shared by the views (formerly state.js), plus the layout switches.
import { reactive } from "vue";
import { api } from "../api";
import { stored } from "../format";
import type { AttachmentRef, Conversation, ConversationDetail, Info, Page } from "../types";

export const PAGES: Record<Page, string> = {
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

export const app = reactive({
  info: null as Info | null,
  conversations: [] as Conversation[],
  route: { page: "chat" as Page, id: null as string | null },
  current: null as ConversationDetail | null, // the open conversation, with its items
  workspace: null as string | null, // for the next new conversation ("" = none)
  busy: false, // a question is being sent, running or waiting for an approval
  waiting: false, // the open conversation waits for the person to approve a change
  model: null as string | null, // fixed for the next question; "" lets the router choose
  memory: null as boolean | null,
  skills: null as boolean | null,
  files: [] as AttachmentRef[], // attachments for the next question
  mode: "general",
  autonomy: null as string | null, // observe | propose | execute_safe
  expanded: new Set<string>(), // projects showing all their conversations
  online: true,
  problem: "", // the page could not be drawn
  // layout
  collapsed: false,
  sideOpen: false,
  searchOpen: false,
  inspecting: null as string | null, // task id shown in the run drawer
  composerFocus: 0, // bumped to ask the composer for focus
});

export function parseRoute(): { page: Page; id: string | null } {
  const [, page = "", id = null] = location.hash.replace(/^#/, "").split("/");
  if (page === "c" && /^[0-9a-f-]{36}$/.test(id || "")) return { page: "chat", id };
  return { page: (page in PAGES ? page : "chat") as Page, id: null };
}

export function go(page: Page, id: string | null = null): void {
  const hash = page === "chat" ? (id ? `#/c/${id}` : "#/") : `#/${page}`;
  if (location.hash !== hash) location.hash = hash;
  else window.dispatchEvent(new HashChangeEvent("hashchange"));
}

export async function refreshConversations(): Promise<void> {
  try {
    app.conversations = await api<Conversation[]>("/ui/conversations");
    app.online = true;
    const fresh = app.conversations.find((c) => c.id === app.current?.id);
    if (fresh && app.current) app.current.title = fresh.title; // renamed from the sidebar
  } catch {
    app.online = false;
  }
}

export async function refreshInfo(): Promise<void> {
  app.info = await api<Info>("/ui/info");
}

/** A remembered on/off switch for the next question (default on). */
export function remembered(key: "memory" | "skills"): boolean {
  if (app[key] === null) app[key] = stored("local", `taw-${key}`) !== "off";
  return app[key] as boolean;
}

export function remember(key: "memory" | "skills", on: boolean): void {
  app[key] = on;
  stored("local", `taw-${key}`, on ? "on" : "off");
}

export const narrow = () => window.matchMedia("(max-width: 760px)").matches;

export function toggleSidebar(): void {
  if (narrow()) app.sideOpen = !app.sideOpen;
  else app.collapsed = !app.collapsed;
}

export function newTask(): void {
  app.sideOpen = false;
  go("chat");
  app.composerFocus += 1;
}
