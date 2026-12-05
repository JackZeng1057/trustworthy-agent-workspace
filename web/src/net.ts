// Whether taw-api answers. `link.online` follows every request: false once one cannot
// reach the server at all (taw-api stopped, network down), true again on the next answer.
import { reactive } from "vue";
import { lang, t } from "./i18n.ts"; // with .ts: node --test loads it directly

export const link = reactive({ online: true });

/** The server did not answer at all: stopped, or the network is down. */
export class Offline extends Error {
  constructor() {
    super(
      t(
        "Cannot reach the TAW service: it may have stopped. Run taw-api again, then retry.",
        "连不上 TAW 服务：它可能已经停了。重新运行 taw-api 后再试。",
      ),
    );
  }
}

/** fetch, with "no answer at all" turned into Offline (a cancelled stream stays an AbortError).
 * Every request says the page's language, so the server answers in it (design.md 9.74). */
export async function reach(path: string, init: RequestInit): Promise<Response> {
  let response: Response;
  const headers = new Headers(init.headers);
  headers.set("X-TAW-Lang", lang.value);
  try {
    response = await fetch(path, { ...init, headers });
  } catch (error) {
    if ((error as Error)?.name === "AbortError") throw error;
    link.online = false;
    throw new Offline();
  }
  link.online = true;
  return response;
}
