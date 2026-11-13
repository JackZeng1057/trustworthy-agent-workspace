// Shapes of what taw-api returns to the page (only the fields the page reads).

export interface Info {
  version: string;
  model: string;
  models: string[];
  context_limit: number;
  search: string;
  compaction: boolean;
  mcp_tools: number;
  workspaces: string[];
  token_required: boolean;
  provider: { host?: string; https?: boolean };
}

export interface Conversation {
  id: string;
  title: string;
  workspace: string | null;
  status: string;
  turns: number;
}

export interface Step {
  kind: string;
  text: string;
  at: number;
}

export interface Counters {
  model_calls?: number;
  tool_calls?: number;
  input_tokens?: number;
  cached_input_tokens?: number;
  output_tokens?: number;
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
  draft?: string; // streamed answer text so far
}

export interface ConversationDetail extends Conversation {
  items: Item[];
}

export interface StreamMessage {
  last: number;
  steps: Step[];
  draft: { reset?: boolean; text?: string };
  task: Partial<Item> & { status: string };
}

export type Page =
  | "chat" | "tools" | "files" | "actions" | "memory" | "skills" | "mcp" | "safety" | "provider";
