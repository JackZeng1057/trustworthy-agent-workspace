// Provider profiles on the page (design.md 5.13): shapes from profile_routes.py and the
// words the cards use. No key ever reaches the page; `has_key` only says one is stored.
import { locale, tokens } from "./format";
import { t } from "./i18n";
import type { IconName } from "./icons";

export type Kind = "official" | "third_party" | "local";
export type Verdict = "ok" | "warn" | "fail" | "skip" | "note";

export interface Usage {
  calls: number; input_tokens?: number; cached_input_tokens?: number; output_tokens?: number;
  last_ok?: number; failures?: number; last_failure?: number; last_error?: string;
}
export interface CheckResult {
  at: number; model: string; verdict: "ok" | "warn" | "fail"; input_tokens: number; where: string;
  checks: { name: string; verdict: Verdict; detail: string }[];
}
export interface Profile {
  name: string; host: string; protocol: string; default_model: string; models: string[];
  has_key: boolean; kind: Kind; usage: Usage | null; check: CheckResult | null;
}
export interface Switch { at: number; from: string; to: string; via: string }
export interface Listing { active: string; edited: boolean; usage_days: number; profiles: Profile[]; history: Switch[] }
export interface Preset {
  id: string; label: string; kind: Kind; protocol: string; base_url: string; models: string[]; key_page: string;
}
export interface Detail {
  name: string; base_url: string; protocol: string; models: string[]; default_model: string;
  has_key: boolean; context_limit: number | null;
}

export const protocols = (): [string, string][] => [
  ["openai-compatible", t("OpenAI-compatible", "OpenAI 兼容")],
  ["anthropic-native", t("Anthropic native", "Anthropic 原生")],
  ["ollama", t("Ollama (this computer)", "Ollama（本机）")],
  ["lmstudio", t("LM Studio (this computer)", "LM Studio（本机）")],
];
export const protocolName = (id: string) => protocols().find(([key]) => key === id)?.[1] || id;
export const isLocal = (protocol: string) => protocol === "ollama" || protocol === "lmstudio";

// Getters, so each read follows the page's language.
export const KIND: Record<Kind, { label: string; tone: string; note: string }> = {
  official: {
    get label() { return t("Official", "官方"); }, tone: "green",
    get note() { return t("Requests go straight to the model's maker", "请求直接发给模型厂商"); },
  },
  third_party: {
    get label() { return t("Third party", "第三方"); }, tone: "orange",
    get note() {
      return t(
        "Your questions and the files the agent reads all pass through this service",
        "你的问题和 Agent 读到的文件内容都会经过这家服务",
      );
    },
  },
  local: {
    get label() { return t("This computer", "本机"); }, tone: "",
    get note() { return t("Data never leaves this computer", "数据不出这台电脑"); },
  },
};

export const VERDICT: Record<string, { icon: IconName; label: string; tone: string }> = {
  ok: { icon: "check", get label() { return t("Check passed", "检测通过"); }, tone: "green" },
  warn: { icon: "alert", get label() { return t("Works, with notes", "能用，有提示"); }, tone: "orange" },
  fail: { icon: "close", get label() { return t("Check failed", "检测没通过"); }, tone: "red" },
  skip: { icon: "minus", get label() { return t("Skipped", "跳过"); }, tone: "" },
  note: { icon: "info", get label() { return t("Note", "说明"); }, tone: "" },
};

export function ago(seconds?: number | null): string {
  if (!seconds) return "";
  const gone = Math.max(0, Date.now() / 1000 - seconds);
  if (gone < 60) return t("just now", "刚刚");
  const n = (unit: number) => Math.floor(gone / unit);
  if (gone < 3600) return t(`${n(60)} min ago`, `${n(60)} 分钟前`);
  if (gone < 86_400) return t(`${n(3600)} h ago`, `${n(3600)} 小时前`);
  if (gone < 30 * 86_400) return t(`${n(86_400)} d ago`, `${n(86_400)} 天前`);
  return new Date(seconds * 1000).toLocaleDateString(locale());
}

/** "32 次调用 · 输入 1.2M（缓存 68%）· 输出 40k" — what the profile was used for lately. */
export function usageLine(usage: Usage | null): string {
  if (!usage || !usage.calls) return t("No model calls through it yet", "还没通过它调用过模型");
  const given = usage.input_tokens || 0;
  const hit = given ? Math.round(((usage.cached_input_tokens || 0) * 100) / given) : 0;
  const out = tokens(usage.output_tokens);
  return t(
    `${usage.calls} calls · input ${tokens(given)} tokens (${hit}% cached) · output ${out}`,
    `${usage.calls} 次调用 · 输入 ${tokens(given)} Token（缓存命中 ${hit}%）· 输出 ${out}`,
  );
}

export const VIA: Record<string, string> = {
  get web() { return t("web page", "网页"); },
  get terminal() { return t("terminal", "终端"); },
};
