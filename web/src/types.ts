// Shapes of what taw-api returns to the page (only the fields the page reads).

export interface Info {
  version: string;
  model: string;
  models: string[];
  context_limit: number;
  search: string;
  compaction: boolean;
  mcp_tools: number;
  helpers: boolean; // false: switched off for everyone
  workspaces: string[];
  token_required: boolean;
  provider: { host?: string; https?: boolean };
}

export interface Conversation {
  id: string;
  title: string;
  workspace: string | null;
  status: string;
  error?: string; // of its last question
  turns: number;
}

export interface Step {
  kind: string;
  text: string;
  at: number;
}

/** One read-only helper a task sent (design.md 5.27). */
export interface HelperRun {
  task_id: string;
  round: number;
  title: string;
  task: string;
  status: string;
  step: string; // what it is doing now
  steps: number;
  tokens: number;
  error: string;
  began: number;
  seconds: number;
}

export interface Counters {
  model_calls?: number;
  tool_calls?: number;
  input_tokens?: number;
  cached_input_tokens?: number;
  output_tokens?: number;
  helper_tokens?: number;
}

/** Of one task's own model calls, helpers apart: the newest call's input against the model's
 *  window, and how much of all input the provider's cache served. */
export interface Usage {
  context: number;
  limit: number;
  input: number;
  cached: number;
}

export interface AttachmentRef {
  name: string;
  kind?: string;
  sha256?: string;
  size?: number;
}

export interface Item {
  question: string;
  task_id?: string;
  status: string;
  answer?: string;
  error?: string;
  steps: Step[];
  last: number;
  started?: number;
  attachments?: AttachmentRef[];
  counters?: Counters;
  check?: { kind: string; text: string };
  helpers?: HelperRun[];
  usage?: Usage | null; // null until the first model call is back
  resumable?: boolean; // failed only because the provider could not be used
  stopping?: boolean; // the person pressed stop; it ends at the next safe point
  draft?: string; // streamed answer text so far
}

export interface ConversationDetail extends Conversation {
  items: Item[];
}

export interface StreamMessage {
  last: number;
  steps: Step[];
  draft?: { reset?: boolean; text?: string }; // the stream only
  helpers?: HelperRun[];
  usage?: Usage | null;
  task: Partial<Item> & { status: string };
}

export type Page =
  | "chat" | "tools" | "files" | "actions" | "memory" | "skills" | "mcp" | "safety" | "provider";
