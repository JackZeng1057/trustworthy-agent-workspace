// Provider profiles on the page (design.md 5.13): shapes from profile_routes.py and the
// words the cards use. No key ever reaches the page; `has_key` only says one is stored.
import { tokens } from "./format";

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

export const PROTOCOLS: [string, string][] = [
  ["openai-compatible", "OpenAI 兼容"], ["anthropic-native", "Anthropic 原生"],
  ["ollama", "Ollama（本机）"], ["lmstudio", "LM Studio（本机）"],
];
export const protocolName = (id: string) => PROTOCOLS.find(([key]) => key === id)?.[1] || id;
export const isLocal = (protocol: string) => protocol === "ollama" || protocol === "lmstudio";

export const KIND: Record<Kind, { label: string; tone: string; note: string }> = {
  official: { label: "官方", tone: "green", note: "请求直接发给模型厂商" },
  third_party: { label: "第三方", tone: "orange", note: "你的问题和 Agent 读到的文件内容都会经过这家服务" },
  local: { label: "本机", tone: "", note: "数据不出这台电脑" },
};

export const VERDICT: Record<string, { mark: string; label: string; tone: string }> = {
  ok: { mark: "✓", label: "检测通过", tone: "green" },
  warn: { mark: "!", label: "能用，有提示", tone: "orange" },
  fail: { mark: "✗", label: "检测没通过", tone: "red" },
  skip: { mark: "–", label: "跳过", tone: "" },
  note: { mark: "·", label: "说明", tone: "" },
};

export function ago(seconds?: number | null): string {
  if (!seconds) return "";
  const gone = Math.max(0, Date.now() / 1000 - seconds);
  if (gone < 60) return "刚刚";
  if (gone < 3600) return `${Math.floor(gone / 60)} 分钟前`;
  if (gone < 86_400) return `${Math.floor(gone / 3600)} 小时前`;
  if (gone < 30 * 86_400) return `${Math.floor(gone / 86_400)} 天前`;
  return new Date(seconds * 1000).toLocaleDateString("zh-CN");
}

/** "32 次调用 · 输入 1.2M（缓存 68%）· 输出 40k" — what the profile was used for lately. */
export function usageLine(usage: Usage | null): string {
  if (!usage || !usage.calls) return "还没通过它调用过模型";
  const given = usage.input_tokens || 0;
  const hit = given ? Math.round(((usage.cached_input_tokens || 0) * 100) / given) : 0;
  return `${usage.calls} 次调用 · 输入 ${tokens(given)} Token（缓存命中 ${hit}%）· 输出 ${tokens(usage.output_tokens)}`;
}

export const VIA: Record<string, string> = { web: "网页", terminal: "终端" };
