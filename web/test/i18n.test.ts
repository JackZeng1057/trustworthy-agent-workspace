import test from "node:test";
import assert from "node:assert/strict";
import { lang, normalize, setLang, t } from "../src/i18n.ts";
import { folderName, STATUS } from "../src/format.ts";
import { Offline } from "../src/net.ts";

test("language names from browsers and settings are understood", () => {
  assert.equal(normalize("zh-CN"), "zh");
  assert.equal(normalize("zh_Hans"), "zh");
  assert.equal(normalize("en-US"), "en");
  assert.equal(normalize("EN"), "en");
  assert.equal(normalize("fr-FR"), null);
  assert.equal(normalize(""), null);
  assert.equal(normalize(null), null);
});

test("without a saved choice or a Chinese browser, the page starts in English", () => {
  assert.equal(lang.value, "en"); // node has no localStorage and no navigator.language of zh
});

test("switching changes every text at once, constants included", () => {
  try {
    setLang("zh");
    assert.equal(t("Save", "保存"), "保存");
    assert.equal(STATUS.completed, "已完成");
    assert.equal(folderName(null), "不使用工作区");
    assert.match(new Offline().message, /连不上 TAW 服务/);
    setLang("en");
    assert.equal(t("Save", "保存"), "Save");
    assert.equal(STATUS.completed, "Completed");
    assert.equal(folderName(null), "No workspace");
    assert.match(new Offline().message, /Cannot reach the TAW service/);
  } finally {
    setLang("en");
  }
});

test("every request tells the server the page's language", async () => {
  const realFetch = globalThis.fetch;
  const seen: (string | null)[] = [];
  globalThis.fetch = async (_path: RequestInfo | URL, init?: RequestInit) => {
    seen.push(new Headers(init?.headers).get("X-TAW-Lang"));
    return new Response("{}");
  };
  const { reach } = await import("../src/net.ts");
  try {
    setLang("zh");
    await reach("/ui/info", { headers: { Authorization: "Bearer x" } });
    setLang("en");
    await reach("/ui/info", {});
    assert.deepEqual(seen, ["zh", "en"]);
  } finally {
    globalThis.fetch = realFetch;
    setLang("en");
  }
});
