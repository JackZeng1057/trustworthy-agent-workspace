// Formatting helpers shared by the views. Text is always rendered as text by Vue.
import { lang, t } from "./i18n.ts"; // with .ts: node --test loads it directly

/** The locale for dates and times in the page's language. */
export const locale = () => (lang.value === "zh" ? "zh-CN" : "en-US");

export function tokens(n?: number | null): string {
  if (!n) return "0";
  return n >= 1_000_000 ? `${(n / 1_000_000).toFixed(2)}M` : n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n);
}

export function percent(part?: number | null, whole?: number | null): string {
  return whole ? `${(((part || 0) * 100) / whole).toFixed(1)}%` : "0%";
}

export function clock(seconds?: number | null): string {
  if (!seconds) return "";
  return new Date(seconds * 1000).toLocaleTimeString(locale(), { hour12: false });
}

export function bytes(n: number): string {
  return n >= 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)} MB` : n >= 1024 ? `${(n / 1024).toFixed(1)} KB` : `${n} B`;
}

export function folderName(path?: string | null): string {
  if (!path) return t("No workspace", "不使用工作区");
  return path.split(/[\\/]/).filter(Boolean).pop() || path;
}

// Getters, so each read follows the page's language.
export const STATUS: Record<string, string> = {
  get completed() { return t("Completed", "已完成"); },
  get running() { return t("Running", "进行中"); },
  get failed() { return t("Failed", "失败"); },
  get budget_exceeded() { return t("Over budget", "超出预算"); },
  get interrupted() { return t("Interrupted", "已中断"); },
  get awaiting_approval() { return t("Awaiting approval", "等待批准"); },
  get empty() { return t("Not started", "未开始"); },
};

/** Whether a task ended because the person pressed stop. The server writes the reason, in the
 *  language of the click (design.md 5.27). */
export const wasStopped = (error?: string): boolean =>
  ["Stopped by you.", "已按你的要求停止。"].includes(error || "");

/** A task's status in words and as the dot's class: a stop by the person is not a failure. */
export const statusText = (status: string, error?: string): string =>
  wasStopped(error) ? t("Stopped", "已停止") : STATUS[status] || status;
export const statusDot = (status: string, error?: string): string => (wasStopped(error) ? "dot" : `dot ${status}`);

/** sessionStorage / localStorage that never throws (private mode, blocked storage). */
export function stored(kind: "session" | "local", key: string, value?: string): string | null {
  try {
    const area = kind === "session" ? sessionStorage : localStorage;
    if (value === undefined) return area.getItem(key);
    area.setItem(key, value);
  } catch {
    /* the page works without it */
  }
  return null;
}

export const sleep = (ms: number) => new Promise<void>((done) => setTimeout(done, ms));
