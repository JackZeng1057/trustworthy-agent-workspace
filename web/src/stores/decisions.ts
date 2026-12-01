// What a person decides: file changes (challenge -> approve, so only the change just
// shown can be approved), notes and skills (approval carries the hash of the text shown).
import { post } from "../api";
import { folderName } from "../format";

export const ACTION_STATUS: Record<string, [string, string]> = {
  proposed: ["等待批准", "orange"],
  approved: ["已批准", "orange"],
  rejected: ["已拒绝", ""],
  verified: ["已写入", "green"],
  stale: ["文件已变，未写入", "red"],
  failed: ["写入失败", "red"],
  rolled_back: ["已撤销", ""],
};

export interface Action {
  id: string;
  operation: string;
  path: string;
  status: string;
  added_lines: number;
  removed_lines: number;
  workspace_root: string;
  updated: number;
  decided_by?: string;
}

export interface Proposal {
  id: string;
  proposal_hash: string;
  kind?: string;
  scope?: string;
  classification?: string;
  content?: string;
  source?: string;
  name?: string;
  title?: string;
  description?: string;
  instructions?: string;
  reason?: string;
  replaces?: number | null;
}

// An external tool call (design.md 5.3) is an action too: approved, it runs once and cannot be undone.
const CALL_STATUS: Record<string, [string, string]> = { verified: ["已执行", "green"], failed: ["执行失败", "red"] };

export const statusOf = (a: { operation: string; status: string }): [string, string] =>
  (a.operation === "call" && CALL_STATUS[a.status]) || ACTION_STATUS[a.status] || [a.status, ""];

export const actionTitle = (a: Action) =>
  a.operation === "call"
    ? `调用外部工具 ${a.path}（执行后不能撤销）`
    : `${a.operation === "create" ? "新建" : "修改"} ${a.path}（+${a.added_lines} −${a.removed_lines}）`;

export async function decideAction(action: Action, approve: boolean): Promise<any> {
  if (!approve) return post(`/actions/${action.id}/reject`);
  const challenge = await post<{ proposal_hash: string; nonce: string }>(`/actions/${action.id}/challenge`);
  return post(`/actions/${action.id}/approve`, { proposal_hash: challenge.proposal_hash, nonce: challenge.nonce });
}

export function decideProposal(kind: "memory" | "skills", p: Proposal, approve: boolean): Promise<any> {
  const base = `/${kind}/proposals/${p.id}`;
  return approve ? post(`${base}/approve`, { proposal_hash: p.proposal_hash }) : post(`${base}/reject`);
}

export const KINDS: Record<string, string> = { procedural: "做法", semantic: "知识", episodic: "经历" };
export const CLASSES: Record<string, string> = { public: "公开", internal: "内部", confidential: "机密" };

/** Where a note applies; team notes (design.md 5.22.3) read "团队 finance · 内部". */
export function noteWhere(scope = "", classification = ""): string {
  if (scope.startsWith("team:")) return `团队 ${scope.split("/").pop()} · ${CLASSES[classification] || classification}`;
  if (scope === "user" || scope.startsWith("person:")) return "全局"; // one per person in enterprise mode
  return folderName(scope.replace(/^workspace:/, ""));
}
