// What a person decides: file changes (challenge -> approve, so only the change just
// shown can be approved), notes and skills (approval carries the hash of the text shown).
import { post } from "../api";
import { folderName } from "../format";
import { t } from "../i18n";

// Getters, so each read follows the page's language.
export const ACTION_STATUS: Record<string, [string, string]> = {
  get proposed(): [string, string] { return [t("Awaiting approval", "等待批准"), "orange"]; },
  get approved(): [string, string] { return [t("Approved", "已批准"), "orange"]; },
  get rejected(): [string, string] { return [t("Rejected", "已拒绝"), ""]; },
  get verified(): [string, string] { return [t("Written", "已写入"), "green"]; },
  get stale(): [string, string] { return [t("File changed, not written", "文件已变，未写入"), "red"]; },
  get failed(): [string, string] { return [t("Write failed", "写入失败"), "red"]; },
  get rolled_back(): [string, string] { return [t("Undone", "已撤销"), ""]; },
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
const CALL_STATUS: Record<string, [string, string]> = {
  get verified(): [string, string] { return [t("Ran", "已执行"), "green"]; },
  get failed(): [string, string] { return [t("Run failed", "执行失败"), "red"]; },
};

export const statusOf = (a: { operation: string; status: string }): [string, string] =>
  (a.operation === "call" && CALL_STATUS[a.status]) || ACTION_STATUS[a.status] || [a.status, ""];

export function actionTitle(a: Action): string {
  if (a.operation === "call")
    return t(`Call external tool ${a.path} (cannot be undone once run)`, `调用外部工具 ${a.path}（执行后不能撤销）`);
  const lines = `+${a.added_lines} −${a.removed_lines}`;
  return a.operation === "create"
    ? t(`Create ${a.path} (${lines})`, `新建 ${a.path}（${lines}）`)
    : t(`Edit ${a.path} (${lines})`, `修改 ${a.path}（${lines}）`);
}

export async function decideAction(action: Action, approve: boolean): Promise<any> {
  if (!approve) return post(`/actions/${action.id}/reject`);
  const challenge = await post<{ proposal_hash: string; nonce: string }>(`/actions/${action.id}/challenge`);
  return post(`/actions/${action.id}/approve`, { proposal_hash: challenge.proposal_hash, nonce: challenge.nonce });
}

export function decideProposal(kind: "memory" | "skills", p: Proposal, approve: boolean): Promise<any> {
  const base = `/${kind}/proposals/${p.id}`;
  return approve ? post(`${base}/approve`, { proposal_hash: p.proposal_hash }) : post(`${base}/reject`);
}

export const KINDS: Record<string, string> = {
  get procedural() { return t("How-to", "做法"); },
  get semantic() { return t("Knowledge", "知识"); },
  get episodic() { return t("Experience", "经历"); },
};
export const CLASSES: Record<string, string> = {
  get public() { return t("Public", "公开"); },
  get internal() { return t("Internal", "内部"); },
  get confidential() { return t("Confidential", "机密"); },
};

/** Where a note applies; team notes (design.md 5.22.3) read "Team finance · Internal". */
export function noteWhere(scope = "", classification = ""): string {
  if (scope.startsWith("team:")) {
    const team = scope.split("/").pop();
    const level = CLASSES[classification] || classification;
    return t(`Team ${team} · ${level}`, `团队 ${team} · ${level}`);
  }
  if (scope === "user" || scope.startsWith("person:")) return t("Everywhere", "全局"); // one per person in enterprise mode
  return folderName(scope.replace(/^workspace:/, ""));
}
