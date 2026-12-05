// The page's language: English or Simplified Chinese (design.md 9.74). Every text a person
// reads is written in place as t("English", "中文"). The choice is kept in this browser;
// the first visit follows the browser's language. Each request tells the server the choice
// (X-TAW-Lang), so its error messages come back in the same language.
import { ref } from "vue";

export type Lang = "en" | "zh";
export const LANGS: Lang[] = ["en", "zh"];
export const LANG_NAMES: Record<Lang, string> = { en: "English", zh: "简体中文" };
const KEY = "taw.lang";

export function normalize(value: string | null | undefined): Lang | null {
  const text = (value ?? "").trim().toLowerCase();
  if (text.startsWith("zh")) return "zh";
  if (text.startsWith("en")) return "en";
  return null;
}

function initial(): Lang {
  const saved = typeof localStorage === "undefined" ? null : localStorage.getItem(KEY);
  const browser = typeof navigator === "undefined" ? "" : navigator.language;
  return normalize(saved) ?? normalize(browser) ?? "en";
}

export const lang = ref<Lang>(initial());

function mark(next: Lang): void {
  if (typeof document !== "undefined") document.documentElement.lang = next === "zh" ? "zh-CN" : "en";
}
mark(lang.value);

export function setLang(next: Lang): void {
  lang.value = next;
  if (typeof localStorage !== "undefined") localStorage.setItem(KEY, next);
  mark(next);
}

/** The text in the page's current language (reactive inside templates and computed). */
export function t(en: string, zh: string): string {
  return lang.value === "zh" ? zh : en;
}
