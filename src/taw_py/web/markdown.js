// A small, safe Markdown subset for answers and .md previews: headings, lists, tables,
// code, quotes, rules, **bold** and `code`. Text goes in through textContent, never markup.
import { el } from "./dom.js";

const LIST_ITEM = /^\s*([-*+]|\d+[.)])\s+/;
const FENCE = /^\s*```/;
const QUOTE = /^>\s?/;
const TABLE_ROW = /^\s*\|/;

// Each block reader gets (lines, i) and returns [node, next index], or null if it does not apply.
const BLOCKS = [
  function code(lines, i) {
    if (!FENCE.test(lines[i])) return null;
    let end = i + 1;
    while (end < lines.length && !FENCE.test(lines[end])) end += 1;
    const pre = el("pre");
    pre.append(el("code", "", lines.slice(i + 1, end).join("\n")));
    return [pre, end + 1];
  },
  function heading(lines, i) {
    const match = /^(#{1,6})\s+(.*)$/.exec(lines[i]);
    if (!match) return null;
    const node = el(`h${Math.min(match[1].length + 1, 3)}`);
    inline(match[2], node);
    return [node, i + 1];
  },
  function rule(lines, i) {
    return /^\s*([-*_])(\s*\1){2,}\s*$/.test(lines[i]) ? [el("hr"), i + 1] : null;
  },
  function table(lines, i) {
    if (!TABLE_ROW.test(lines[i]) || !/^\s*\|?\s*:?-{3,}/.test(lines[i + 1] || "")) return null;
    let end = i;
    while (end < lines.length && TABLE_ROW.test(lines[end])) end += 1;
    return [tableOf(lines.slice(i, end)), end];
  },
  function list(lines, i) {
    if (!LIST_ITEM.test(lines[i])) return null;
    const node = el(/^\s*\d/.test(lines[i]) ? "ol" : "ul");
    let end = i;
    for (; end < lines.length && LIST_ITEM.test(lines[end]); end += 1) {
      const item = el("li");
      inline(lines[end].replace(LIST_ITEM, ""), item);
      node.append(item);
    }
    return [node, end];
  },
  function quote(lines, i) {
    if (!QUOTE.test(lines[i])) return null;
    const node = el("blockquote");
    let end = i;
    for (; end < lines.length && QUOTE.test(lines[end]); end += 1) {
      if (end > i) node.append(el("br"));
      inline(lines[end].replace(QUOTE, ""), node);
    }
    return [node, end];
  },
];

export function renderMarkdown(text) {
  const out = document.createDocumentFragment();
  const lines = String(text).replace(/\r\n?/g, "\n").split("\n");
  let paragraph = null;
  for (let i = 0; i < lines.length;) {
    const block = BLOCKS.reduce((found, read) => found || read(lines, i), null);
    if (block) {
      out.append(block[0]);
      [, i] = block;
      paragraph = null;
    } else if (!lines[i].trim()) {
      paragraph = null;
      i += 1;
    } else {
      if (paragraph) paragraph.append(el("br"));
      else out.append((paragraph = el("p")));
      inline(lines[i], paragraph);
      i += 1;
    }
  }
  return out;
}

function tableOf(rows) {
  const cells = (row) => row.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
  const addRow = (row, tag) => {
    const tr = el("tr");
    cells(row).forEach((c) => { const cell = el(tag); inline(c, cell); tr.append(cell); });
    return tr;
  };
  const t = el("table");
  t.append(addRow(rows[0], "th"), ...rows.slice(2).map((row) => addRow(row, "td")));
  const wrap = el("div", "table");
  wrap.append(t);
  return wrap;
}

function inline(text, parent) {
  for (const part of text.split(/(`[^`]+`|\*\*[^*]+\*\*)/)) {
    if (!part) continue;
    if (part.length > 1 && part.startsWith("`") && part.endsWith("`")) parent.append(el("code", "", part.slice(1, -1)));
    else if (part.length > 3 && part.startsWith("**") && part.endsWith("**")) parent.append(el("strong", "", part.slice(2, -2)));
    else parent.append(document.createTextNode(part));
  }
}
