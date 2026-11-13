// Live feed of a running task: steps and answer text pushed by the server (SSE over
// fetch, so the access token can ride in a header). Resolves with the task once it
// stops running, or null when the feed ended first; the caller then polls.
import { openStream } from "./api.js";

export async function followStream(taskId, after, onMessage, isCurrent) {
  const response = await openStream(`/ui/tasks/${taskId}/stream?after=${after}`);
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) return null;
      if (!isCurrent()) return null; // the view was replaced: stop reading
      buffer += decoder.decode(value, { stream: true });
      const blocks = buffer.split("\n\n");
      buffer = blocks.pop();
      for (const block of blocks) {
        const line = block.split("\n").find((l) => l.startsWith("data: "));
        if (!line) continue; // keep-alive comment
        const message = JSON.parse(line.slice(6));
        onMessage(message);
        if (message.task.status !== "running") return message.task;
      }
    }
  } finally {
    reader.cancel().catch(() => {});
  }
}
