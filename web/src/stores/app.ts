// Page state shared by the views (formerly state.js), plus the layout switches.
import { reactive } from "vue";
import { api } from "../api";
import { stored } from "../format";
import { t } from "../i18n";
import type { AttachmentRef, Conversation, ConversationDetail, Info, Page } from "../types";

// Getters, so each read follows the page's language.
export const PAGES: Record<Page, string> = {
  get chat() { return t("Chat", "对话"); },
  get tools() { return t("Tools & diagnostics", "工具与诊断"); },
  get files() { return t("Project files", "项目文件"); },
  get actions() { return t("File changes", "文件操作"); },
  get memory() { return t("Memory", "记忆"); },
  get skills() { return t("Skills", "技能"); },
  get mcp() { return t("MCP servers", "MCP 服务"); },
  get safety() { return t("Capabilities & safety", "能力与安全"); },
  get provider() { return t("Providers", "模型服务"); },
};

/** The pages listed under "Settings". */
export const isSetting = (page: Page) => page !== "chat" && page !== "files" && page !== "actions";

export type Helpers = "off" | "auto" | "on";

export const app = reactive({
  info: null as Info | null,
  conversations: [] as Conversation[],
  route: { page: "chat" as Page, id: null as string | null },
  current: null as ConversationDetail | null, // the open conversation, with its items
  workspace: null as string | null, // for the next new conversation ("" = none)
  busy: false, // a question is being sent, running or waiting for an approval
  waiting: false, // the open conversation waits for the person to approve a change
  draft: "", // a question left in the box while the settings are open
  model: null as string | null, // fixed for the next question; "" lets the router choose
  memory: null as boolean | null,
  skills: null as boolean | null,
  files: [] as AttachmentRef[], // attachments for the next question
  mode: "general",
  helpers: null as Helpers | null, // who decides about sending helpers
  autonomy: null as string | null, // observe | propose | execute_safe
  expanded: new Set<string>(), // projects showing all their conversations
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
    const fresh = app.conversations.find((c) => c.id === app.current?.id);
    if (fresh && app.current) app.current.title = fresh.title; // renamed from the sidebar
  } catch {
    /* link.online already says whether the server answered */
  }
}

export async function refreshInfo(): Promise<void> {
  app.info = await api<Info>("/ui/info");
}

/** Whether the next question may send helpers: never, the model decides, always (5.27). */
export function helpersChoice(): Helpers {
  if (app.helpers === null) {
    const saved = stored("local", "taw-helpers");
    app.helpers = saved === "off" || saved === "on" ? saved : "auto";
  }
  return app.helpers;
}

export function chooseHelpers(value: Helpers): void {
  app.helpers = value;
  stored("local", "taw-helpers", value);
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
