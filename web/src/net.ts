// Whether taw-api answers. `link.online` follows every request: false once one cannot
// reach the server at all (taw-api stopped, network down), true again on the next answer.
import { reactive } from "vue";

export const link = reactive({ online: true });

/** The server did not answer at all: stopped, or the network is down. */
export class Offline extends Error {
  constructor() {
    super("连不上 TAW 服务：它可能已经停了。重新运行 taw-api 后再试。");
  }
}

/** fetch, with "no answer at all" turned into Offline (a cancelled stream stays an AbortError). */
export async function reach(path: string, init: RequestInit): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(path, init);
  } catch (error) {
    if ((error as Error)?.name === "AbortError") throw error;
    link.online = false;
    throw new Offline();
  }
  link.online = true;
  return response;
}
