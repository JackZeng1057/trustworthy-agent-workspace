// Talks to taw-api. A 401 opens the access-token box; the token lives only in this
// tab's sessionStorage.
import { reactive } from "vue";
import { stored } from "./format";

export const gate = reactive({ open: false, message: "" });
let token = stored("session", "taw-token") || "";

export class Unauthorized extends Error {}

export async function api<T = any>(path: string, options: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(path, { ...options, headers });
  if (response.status === 401) {
    gate.open = true;
    gate.message = token ? "口令不对，请重新输入。" : "";
    throw new Unauthorized("需要访问口令");
  }
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail || "");
    throw new Error(`${response.status} ${detail}`);
  }
  return body as T;
}

export const post = <T = any>(path: string, body?: unknown) =>
  api<T>(path, { method: "POST", body: JSON.stringify(body || {}) });

export const send = <T = any>(method: string, path: string, body?: unknown) =>
  api<T>(path, { method, body: body === undefined ? undefined : JSON.stringify(body) });

/** A streaming GET with the access token; the caller reads `response.body`. */
export async function openStream(path: string): Promise<Response> {
  const response = await fetch(path, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
  if (!response.ok || !response.body) throw new Error(`${response.status}`);
  return response;
}

export function unlock(value: string): void {
  token = value.trim();
  stored("session", "taw-token", token);
  gate.open = false;
}

export const errorText = (error: unknown) => (error instanceof Error ? error.message : String(error));
