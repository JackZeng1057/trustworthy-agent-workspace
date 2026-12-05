// Talks to taw-api. A 401 opens the access-token box; the token lives only in this
// tab's sessionStorage. Every request goes through net.ts, which keeps `link.online`.
import { reactive } from "vue";
import { stored } from "./format";
import { t } from "./i18n";
import { reach } from "./net";

export { link, Offline } from "./net";

export const gate = reactive({ open: false, message: "" });
let token = stored("session", "taw-token") || "";

export class HttpError extends Error {
  constructor(public readonly status: number, message: string) {
    super(message);
  }
}

export class Unauthorized extends HttpError {
  constructor(message = t("Access token required", "需要访问口令")) {
    super(401, message);
  }
}

function openGate(): never {
  gate.open = true;
  gate.message = token ? t("Wrong token. Please enter it again.", "口令不对，请重新输入。") : "";
  throw new Unauthorized();
}

export async function api<T = any>(path: string, options: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await reach(path, { ...options, headers });
  if (response.status === 401) openGate();
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    // People read the server's own words; the bare status code only when it said nothing.
    const detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail || "");
    throw new HttpError(response.status, detail || `HTTP ${response.status}`);
  }
  return body as T;
}

export const post = <T = any>(path: string, body?: unknown) =>
  api<T>(path, { method: "POST", body: JSON.stringify(body || {}) });

export const send = <T = any>(method: string, path: string, body?: unknown) =>
  api<T>(path, { method, body: body === undefined ? undefined : JSON.stringify(body) });

/** A streaming GET with the access token; the caller reads `response.body`. */
export async function openStream(path: string, signal?: AbortSignal): Promise<Response> {
  const response = await reach(path, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    signal,
  });
  if (response.status === 401) openGate();
  if (!response.ok || !response.body) throw new HttpError(response.status, `${response.status}`);
  return response;
}

export function unlock(value: string): void {
  token = value.trim();
  stored("session", "taw-token", token);
  gate.open = false;
}

export const errorText = (error: unknown) => (error instanceof Error ? error.message : String(error));
