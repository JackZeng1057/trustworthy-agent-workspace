// Talks to taw-api. A 401 opens the access-token box; the token lives only in this
// tab's sessionStorage.
import { $, stored } from "./dom.js";

let token = stored("session", "taw-token") || "";
let onUnlocked = () => {};

export class Unauthorized extends Error {}

export async function api(path, options = {}) {
  const headers = { "Content-Type": "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(path, { ...options, headers });
  if (response.status === 401) {
    showGate(token ? "口令不对，请重新输入。" : "");
    throw new Unauthorized("需要访问口令");
  }
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail || "");
    throw new Error(`${response.status} ${detail}`);
  }
  return body;
}

// A streaming GET with the access token; the caller reads `response.body`.
export async function openStream(path) {
  const response = await fetch(path, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
  if (!response.ok || !response.body) throw new Error(`${response.status}`);
  return response;
}

export const post = (path, body) => api(path, { method: "POST", body: JSON.stringify(body || {}) });

function showGate(message) {
  $("gate").hidden = false;
  $("gate-error").textContent = message;
  $("gate-token").focus();
}

export function wireGate(unlocked) {
  onUnlocked = unlocked;
  $("gate-form").addEventListener("submit", (event) => {
    event.preventDefault();
    token = $("gate-token").value.trim();
    stored("session", "taw-token", token);
    $("gate").hidden = true;
    onUnlocked();
  });
}
