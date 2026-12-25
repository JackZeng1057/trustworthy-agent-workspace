// A small, safe Markdown subset for answers and .md previews: headings, lists, tables,
// code, quotes, rules, **bold** and `code`. Everything becomes Vue nodes with text
// children, never markup, so nothing a model or a file returns can become HTML.
import { h, type VNode } from "vue";

const LIST_ITEM = /^\s*([-*+]|\d+[.)])\s+/;
const FENCE = /^\s*```/;
const QUOTE = /^>\s?/;
const TABLE_ROW = /^\s*\|/;

type Block = [VNode, number] | null;
type Reader = (lines: string[], i: number) => Block;

function inline(text: string): (VNode | string)[] {
  const out: (VNode | string)[] = [];
  for (const part of text.split(/(`[^`]+`|\*\*[^*]+\*\*)/)) {
    if (!part) continue;
    if (part.length > 1 && part.startsWith("`") && part.endsWith("`")) out.push(h("code", part.slice(1, -1)));
    else if (part.length > 3 && part.startsWith("**") && part.endsWith("**")) out.push(h("strong", inline(part.slice(2, -2))));
    else out.push(part);
  }
  return out;
}

function tableOf(rows: string[]): VNode {
  const cells = (row: string) => row.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
  const row = (line: string, tag: "th" | "td") => h("tr", cells(line).map((c) => h(tag, inline(c))));
  return h("div", { class: "table" }, [h("table", [row(rows[0], "th"), ...rows.slice(2).map((r) => row(r, "td"))])]);
}

const BLOCKS: Reader[] = [
  (lines, i) => {
    if (!FENCE.test(lines[i])) return null;
    let end = i + 1;
    while (end < lines.length && !FENCE.test(lines[end])) end += 1;
    return [h("pre", [h("code", lines.slice(i + 1, end).join("\n"))]), end + 1];
  },
  (lines, i) => {
    const match = /^(#{1,6})\s+(.*)$/.exec(lines[i]);
    return match ? [h(`h${Math.min(match[1].length + 1, 3)}`, inline(match[2])), i + 1] : null;
  },
  (lines, i) => (/^\s*([-*_])(\s*\1){2,}\s*$/.test(lines[i]) ? [h("hr"), i + 1] : null),
  (lines, i) => {
    if (!TABLE_ROW.test(lines[i]) || !/^\s*\|?\s*:?-{3,}/.test(lines[i + 1] || "")) return null;
    let end = i;
    while (end < lines.length && TABLE_ROW.test(lines[end])) end += 1;
    return [tableOf(lines.slice(i, end)), end];
  },
  (lines, i) => {
    if (!LIST_ITEM.test(lines[i])) return null;
    const items: VNode[] = [];
    let end = i;
    for (; end < lines.length && LIST_ITEM.test(lines[end]); end += 1) {
      items.push(h("li", inline(lines[end].replace(LIST_ITEM, ""))));
    }
    return [h(/^\s*\d/.test(lines[i]) ? "ol" : "ul", items), end];
  },
  (lines, i) => {
    if (!QUOTE.test(lines[i])) return null;
    const parts: (VNode | string)[] = [];
    let end = i;
    for (; end < lines.length && QUOTE.test(lines[end]); end += 1) {
      if (end > i) parts.push(h("br"));
      parts.push(...inline(lines[end].replace(QUOTE, "")));
    }
    return [h("blockquote", parts), end];
  },
];

export function renderMarkdown(text: string): VNode[] {
  const out: VNode[] = [];
  const lines = String(text).replace(/\r\n?/g, "\n").split("\n");
  let paragraph: (VNode | string)[] | null = null;
  for (let i = 0; i < lines.length;) {
    const block = BLOCKS.reduce<Block>((found, read) => found || read(lines, i), null);
    if (block) {
      out.push(block[0]);
      i = block[1];
      paragraph = null;
    } else if (!lines[i].trim()) {
      paragraph = null;
      i += 1;
    } else {
      if (paragraph) paragraph.push(h("br"));
      else out.push(h("p", (paragraph = [])));
      paragraph.push(...inline(lines[i]));
      i += 1;
    }
  }
  return out;
}
