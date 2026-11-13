// Small DOM helpers shared by every view. Text always goes in through textContent,
// so nothing a model, a tool or a file returns can become markup.

const PATHS = {
  more: "M5 12h.01M12 12h.01M19 12h.01",
  plus: "M12 5v14M5 12h14",
  close: "m6 6 12 12M18 6 6 18",
  search: "M21 21l-5-5M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0",
  sidebar: "M4 4h16v16H4zM9 4v16",
  panel: "M4 4h16v16H4zM15 4v16",
  compose: "M12 4H5v15h15v-7M14 5l5 5M10 14l1-5 7-7 4 4-7 7z",
  chat: "M4 4h16v12H9l-5 4z",
  folder: "M3 6h6l2 2h10v12H3z",
  chevron: "m9 5 7 7-7 7",
  refresh: "M20 5v6h-6M20 11a8 8 0 1 0-2.3 6",
  shield: "m12 3-7 3v5c0 4 3 8 7 10 4-2 7-6 7-10V6zM9 12l2 2 4-4",
  settings: "M4 7h16M4 17h16M8 4v6M16 14v6",
  tools: "m14 6 4 4M4 20l5-1L20 8l-4-4L5 15z",
  plug: "M8 3v5m8-5v5M5 8h14v3a7 7 0 0 1-14 0zM12 18v4",
  file: "M6 3h8l4 4v14H6zM14 3v5h5M9 12h6m-6 4h6",
  code: "m8 7-5 5 5 5m8-10 5 5-5 5m-3-13-2 16",
  arrow: "M12 19V5m-6 6 6-6 6 6",
  check: "m5 12 4 4L19 6",
  monitor: "M3 4h18v13H3zM12 17v4m-4 0h8",
  spark: "m12 3 2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5z",
  history: "M3 4v6h6M3 10a9 9 0 1 1 2 8M12 7v6l4 2",
  alert: "M12 8v5M12 16h.01M10.3 4 2.5 18a2 2 0 0 0 1.7 3h15.6a2 2 0 0 0 1.7-3L13.7 4a2 2 0 0 0-3.4 0z",
  fold: "M4 6h16M4 12h10M4 18h7",
  clip: "m21 11-8.5 8.5a5 5 0 0 1-7-7L14 4a3.5 3.5 0 0 1 5 5l-8.5 8.5a2 2 0 0 1-3-3L15 7",
};
const SVG = "http://www.w3.org/2000/svg";

export function icon(name, size = 16) {
  const svg = document.createElementNS(SVG, "svg");
  const attrs = { class: "icon", width: size, height: size, viewBox: "0 0 24 24", fill: "none",
    stroke: "currentColor", "stroke-width": 1.6, "stroke-linecap": "round",
    "stroke-linejoin": "round", "aria-hidden": "true" };
  for (const [key, value] of Object.entries(attrs)) svg.setAttribute(key, value);
  const path = document.createElementNS(SVG, "path");
  path.setAttribute("d", PATHS[name] || PATHS.file);
  svg.append(path);
  return svg;
}

export function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = text;
  return node;
}

export function button(className, children, onClick, label) {
  const node = el("button", className);
  node.type = "button";
  node.append(...[].concat(children));
  if (onClick) node.addEventListener("click", onClick);
  if (label) { node.title = label; node.setAttribute("aria-label", label); }
  return node;
}

export const $ = (id) => document.getElementById(id);

export function tokens(n) {
  if (!n) return "0";
  return n >= 1_000_000 ? `${(n / 1_000_000).toFixed(2)}M` : n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n);
}

export function percent(part, whole) {
  return whole ? `${((part * 100) / whole).toFixed(1)}%` : "0%";
}

export function clock(seconds) {
  if (!seconds) return "";
  return new Date(seconds * 1000).toLocaleTimeString("zh-CN", { hour12: false });
}

export function bytes(n) {
  return n >= 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)} MB` : n >= 1024 ? `${(n / 1024).toFixed(1)} KB` : `${n} B`;
}

export function folderName(path) {
  if (!path) return "不使用工作区";
  return path.split(/[\\/]/).filter(Boolean).pop() || path;
}

export const STATUS = {
  completed: "已完成",
  running: "进行中",
  failed: "失败",
  budget_exceeded: "超出预算",
  interrupted: "已中断",
  awaiting_approval: "等待批准",
  empty: "未开始",
};

export function stored(kind, key, value) {
  try {
    const area = kind === "session" ? sessionStorage : localStorage;
    if (value === undefined) return area.getItem(key);
    area.setItem(key, value);
  } catch { /* private mode or blocked storage: the page works without it */ }
  return null;
}

// Rows of "label  value" pairs as a definition-like list.
export function rows(pairs) {
  const box = el("div", "rows");
  for (const [k, v] of pairs) {
    const row = el("div");
    const value = v instanceof Node ? v : el("span", "v", v);
    if (v instanceof Node) value.classList.add("v");
    row.append(el("span", "k", k), value);
    box.append(row);
  }
  return box;
}
