import test from "node:test";
import assert from "node:assert/strict";
import { setLang } from "../src/i18n.ts";
import { link, Offline, reach } from "../src/net.ts";

setLang("zh"); // these checks read the Chinese side; test/i18n.test.ts covers English

const realFetch = globalThis.fetch;

test("a server that does not answer reads as offline, in plain words", async () => {
  globalThis.fetch = async () => { throw new TypeError("Failed to fetch"); };
  try {
    await assert.rejects(reach("/ui/info", {}), (error: Error) => {
      assert.ok(error instanceof Offline);
      assert.match(error.message, /连不上 TAW 服务/);
      assert.doesNotMatch(error.message, /Failed to fetch/);
      return true;
    });
    assert.equal(link.online, false);
  } finally {
    globalThis.fetch = realFetch;
  }
});

test("any answer, even an error status, means it is back", async () => {
  link.online = false;
  globalThis.fetch = async () => new Response("{}", { status: 404 });
  try {
    const response = await reach("/tasks/x", {});
    assert.equal(response.status, 404);
    assert.equal(link.online, true);
  } finally {
    globalThis.fetch = realFetch;
  }
});

test("a stream the page cancels is not mistaken for a lost server", async () => {
  link.online = true;
  globalThis.fetch = async () => { throw new DOMException("aborted", "AbortError"); };
  try {
    await assert.rejects(reach("/tasks/x/stream", {}), { name: "AbortError" });
    assert.equal(link.online, true);
  } finally {
    globalThis.fetch = realFetch;
  }
});
