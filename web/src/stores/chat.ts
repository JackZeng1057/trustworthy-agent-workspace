// The open conversation: loading it, asking, following a running task (stream first,
// polling as the fallback), resuming. Views only draw `app.current`.
import { reactive } from "vue";
import { api, errorText, HttpError, openStream, post, Unauthorized } from "../api";
import { sleep } from "../format";
import { t } from "../i18n";
import type { ConversationDetail, Item, StreamMessage } from "../types";
import { app, go, helpersChoice, refreshConversations } from "./app";

const POLL_MS = 600;
const ACTIVE = new Set(["running", "awaiting_approval"]); // no new question meanwhile
let generation = 0; // bumps on every load, so followers of a previous view stop
let streamAbort: AbortController | null = null;

function isTerminalError(error: unknown): boolean {
  return error instanceof Unauthorized || (error instanceof HttpError && error.status === 404);
}

/** Bumped when a task settles, so the run drawer and the composer can refresh. */
export const events = reactive({ settled: 0, lastSettled: "" });

function recount(): void {
  const items = app.current?.items || [];
  app.busy = items.some((item) => ACTIVE.has(item.status));
  app.waiting = items.some((item) => item.status === "awaiting_approval");
}

export async function loadConversation(id: string | null): Promise<void> {
  streamAbort?.abort();
  streamAbort = new AbortController();
  const gen = ++generation;
  app.current = null;
  app.busy = false;
  app.waiting = false;
  if (!id) return;
  const found = await api<ConversationDetail>(`/ui/conversations/${id}`);
  if (gen !== generation) return;
  app.current = found;
  recount();
  // Follow the reactive copies (app.current.items), not `found`: changes must reach the view.
  for (const item of app.current.items) if (item.status === "running" && item.task_id) void follow(item, gen);
}

export async function ask(question: string, pending: Item[]): Promise<void> {
  const gen = generation;
  const sent = [...app.files]; // what goes with this question, whatever is picked meanwhile
  app.busy = true;
  const item: Item = { question, attachments: sent.map(({ name, kind }) => ({ name, kind })),
    status: "running", steps: [], last: 0, started: Date.now() / 1000 };
  const list = app.current ? app.current.items : pending;
  list.push(item);
  const live = list[list.length - 1]; // the reactive copy
  try {
    const body: Record<string, unknown> = app.current
      ? { objective: question, conversation_id: app.current.id }
      : { objective: question, workspace: app.workspace || null };
    Object.assign(body, { autonomy: app.autonomy, memory: app.memory, model: app.model || null,
      skills: app.skills, mode: app.mode, helpers: helpersChoice(),
      attachments: sent.map(({ name, sha256 }) => ({ name, sha256 })) });
    const created = await post<{ conversation_id: string; task_id: string }>("/ui/conversations/ask", body);
    app.files = app.files.filter((file) => !sent.includes(file)); // only those that went
    void refreshConversations();
    // The person opened something else meanwhile: the new conversation is in the list; stay.
    if (gen !== generation) return;
    if (!app.current) { pending.splice(0); go("chat", created.conversation_id); return; }
    live.task_id = created.task_id;
    if (gen === generation) void follow(live, gen);
  } catch (error) {
    const why = errorText(error);
    Object.assign(live, { status: "failed", error: t(`Could not start: ${why}`, `没能开始：${why}`) });
    if (gen === generation) recount(); // another conversation's send lock is not ours to lift
  }
}

async function streamed(
  item: Item,
  gen: number,
  signal?: AbortSignal,
): Promise<Partial<Item> | null> {
  const response = await openStream(`/ui/tasks/${item.task_id}/stream?after=${item.last}`, signal);
  const reader = response.body!.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done || gen !== generation) return null;
      buffer += decoder.decode(value, { stream: true });
      const blocks = buffer.split("\n\n");
      buffer = blocks.pop() || "";
      for (const block of blocks) {
        const line = block.split("\n").find((l) => l.startsWith("data: "));
        if (!line) continue; // keep-alive comment
        const message = JSON.parse(line.slice(6)) as StreamMessage;
        item.last = message.last;
        item.steps.push(...message.steps);
        if (message.helpers) item.helpers = message.helpers;
        if (message.usage) item.usage = message.usage;
        if (message.draft?.reset) item.draft = "";
        if (message.draft?.text) item.draft = (item.draft || "") + message.draft.text;
        if (message.task.status !== "running") return message.task;
      }
    }
  } finally {
    reader.cancel().catch(() => {});
  }
}

/** A running task: the server pushes steps and answer text; polling is the fallback. */
export async function follow(item: Item, gen = generation): Promise<void> {
  const signal = streamAbort?.signal;
  try {
    const task = await streamed(item, gen, signal);
    if (task) { settle(item, task, gen); return; }
  } catch (error) {
    if (gen !== generation || isTerminalError(error)) return;
    /* no stream (older server, proxy): fall through to polling */
  }
  while (gen === generation) {
    let data: StreamMessage;
    try {
      data = await api<StreamMessage>(`/ui/tasks/${item.task_id}/steps?after=${item.last}`);
    } catch (error) {
      if (isTerminalError(error)) return;
      await sleep(POLL_MS * 3);
      continue;
    }
    if (gen !== generation) return;
    item.last = data.last;
    item.steps.push(...data.steps);
    if (data.helpers) item.helpers = data.helpers;
    if (data.usage) item.usage = data.usage;
    if (data.task.status !== "running") { settle(item, data.task, gen); return; }
    await sleep(POLL_MS);
  }
}

/** The task stopped running: take its answer (or what it waits for). */
function settle(item: Item, task: Partial<Item>, gen: number): void {
  if (gen !== generation) return;
  const { steps: _ignored, ...rest } = task;
  Object.assign(item, rest, { draft: "", stopping: false });
  recount();
  void refreshConversations();
  events.lastSettled = item.task_id || "";
  events.settled += 1;
}

/** The running question of the open conversation, once the server has accepted it. */
export const runningItem = (): Item | undefined =>
  app.current?.items.find((item) => item.status === "running" && item.task_id);

/** Stop it, its helpers with it; the followed task then settles as usual. */
export async function stop(item: Item): Promise<void> {
  if (item.stopping) return;
  item.stopping = true;
  try {
    await post(`/tasks/${item.task_id}/cancel`);
  } catch (error) {
    item.stopping = false;
    if (!(error instanceof HttpError && error.status === 409)) throw error; // it had just ended
  }
}

/** Carry on after an interruption, or after the proposals were decided. */
export async function resume(item: Item, call = true): Promise<void> {
  if (call) {
    if (app.busy && item.status !== "awaiting_approval") return;
    app.busy = true;
    await post(`/tasks/${item.task_id}/resume`);
  }
  item.status = "running";
  item.error = "";
  app.waiting = false;
  recount();
  void follow(item);
}

export async function feedback(taskId: string, good: boolean): Promise<void> {
  await post(`/tasks/${taskId}/feedback`, { good });
}
