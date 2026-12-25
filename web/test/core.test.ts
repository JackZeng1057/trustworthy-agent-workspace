import test from "node:test";
import assert from "node:assert/strict";
import { bytes, folderName, percent, statusDot, statusText, tokens } from "../src/format.ts";
import { setLang } from "../src/i18n.ts";

setLang("zh"); // these checks read the Chinese side; test/i18n.test.ts covers English
import { renderMarkdown } from "../src/markdown.ts";

test("format helpers handle tokens, percent, bytes, and paths", () => {
  assert.equal(tokens(0), "0");
  assert.equal(tokens(950), "950");
  assert.equal(tokens(1500), "1.5k");
  assert.equal(tokens(2_500_000), "2.50M");

  assert.equal(percent(0, 0), "0%");
  assert.equal(percent(25, 100), "25.0%");

  assert.equal(bytes(512), "512 B");
  assert.equal(bytes(2048), "2.0 KB");
  assert.equal(bytes(2 * 1024 * 1024), "2.0 MB");

  assert.equal(folderName(null), "不使用工作区");
  assert.equal(folderName("/Users/demo/project/"), "project");
  assert.equal(folderName("C:\\work\\repo"), "repo");
});

test("a task the person stopped is not shown as a failure", () => {
  for (const reason of ["已按你的要求停止。", "Stopped by you."]) {
    assert.equal(statusText("failed", reason), "已停止");
    assert.equal(statusDot("failed", reason), "dot");
  }
  assert.equal(statusText("failed", "连不上服务"), "失败");
  assert.equal(statusDot("failed", ""), "dot failed");
  assert.equal(statusText("completed"), "已完成");
});

test("renderMarkdown builds safe VNodes for headings, lists, tables, and code fences", () => {
  const md = [
    "# Title **bold** `code`",
    "",
    "- item 1",
    "- item 2",
    "",
    "| col | val |",
    "| --- | --- |",
    "| a   | 1   |",
    "",
    "```python",
    "print(1)",
    "```",
  ].join("\n");

  const nodes = renderMarkdown(md);
  assert.equal(nodes.length, 4);
  assert.equal(nodes[0].type, "h2");
  assert.equal(nodes[1].type, "ul");
  assert.equal(nodes[2].type, "div");
  assert.equal(nodes[3].type, "pre");
});

test("renderMarkdown never interprets raw HTML or script tags as elements", () => {
  const payload = '<img src=x onerror=alert(1)> <script>alert("xss")</script>';
  const nodes = renderMarkdown(payload);
  assert.equal(nodes.length, 1);
  assert.equal(nodes[0].type, "p");
  assert.deepEqual(nodes[0].children, [payload]);
});

test("renderMarkdown shows code inside bold as code, with no stray backticks", () => {
  const [line] = renderMarkdown("**`notes.md` done**");
  const strong = (line.children as any[]).find((part) => part?.type === "strong");
  assert.equal(strong.children[0].type, "code");
  assert.equal(strong.children[0].children, "notes.md");
  assert.ok(!JSON.stringify(line.children).includes("`"));
});
