// File changes: the approval cards under a waiting answer, and the "文件操作" page
// (history, diff, undo). Approving always goes challenge -> approve, so the page can
// only approve the proposal it has just shown.
import { api, post } from "./api.js";
import { $, button, clock, el, folderName, icon } from "./dom.js";

export const ACTION_STATUS = {
  proposed: ["等待批准", "orange"],
  approved: ["已批准", "orange"],
  rejected: ["已拒绝", ""],
  verified: ["已写入", "green"],
  stale: ["文件已变，未写入", "red"],
  failed: ["写入失败", "red"],
  rolled_back: ["已撤销", ""],
};

function diffBlock(text, truncated) {
  const pre = el("pre", "diff mono");
  for (const line of text.split("\n")) {
    const kind = line.startsWith("+++") || line.startsWith("---") || line.startsWith("@@") ? "meta"
      : line.startsWith("+") ? "add" : line.startsWith("-") ? "del" : "";
    pre.append(el("span", kind, `${line}\n`));
  }
  if (truncated) pre.append(el("span", "meta", "…… 改动太长，只显示了前面一部分\n"));
  return pre;
}

function title(action) {
  const verb = action.operation === "create" ? "新建" : "修改";
  return `${verb} ${action.path}（+${action.added_lines} −${action.removed_lines}）`;
}

function badge(action) {
  const [label, tone] = ACTION_STATUS[action.status] || [action.status, ""];
  return el("span", `badge ${tone}`, label);
}

async function decide(action, approve) {
  if (!approve) return post(`/actions/${action.id}/reject`);
  const challenge = await post(`/actions/${action.id}/challenge`);
  return post(`/actions/${action.id}/approve`, { proposal_hash: challenge.proposal_hash, nonce: challenge.nonce });
}

// One proposal: what it changes, the diff, and the two decisions.
function proposalCard(action, onDecided) {
  const card = el("section", "approval");
  const head = el("div", "approval-head");
  head.append(icon("file", 14), el("span", "what", `Agent 提议${title(action)}`), badge(action));
  const body = el("div", "approval-body", "正在读取改动…");
  const problem = el("p", "problem");
  const yes = button("primary", "批准并写入", () => act(true));
  const no = button("ghost", "拒绝", () => act(false));
  const bar = el("div", "approval-actions");
  bar.append(yes, no, el("span", "note", "批准后才会写入文件，写完会回读核对；之后可以在「文件操作」里撤销。"));
  card.append(head, body, bar, problem);
  api(`/actions/${action.id}`).then(
    (detail) => body.replaceChildren(diffBlock(detail.diff, detail.diff_truncated)),
    (error) => { body.textContent = `读不到改动：${error.message}`; },
  );
  async function act(approve) {
    yes.disabled = no.disabled = true;
    problem.textContent = "";
    try {
      onDecided(await decide(action, approve));
    } catch (error) {
      yes.disabled = no.disabled = false;
      problem.textContent = `没有成功：${error.message}`;
    }
  }
  return card;
}

// The cards for a task that is waiting; `onResumed` fires once the task carries on.
export async function approvalCards(taskId, onResumed) {
  const box = el("div", "approvals");
  const actions = await api(`/actions?task_id=${taskId}`);
  const waiting = actions.filter((a) => a.status === "proposed").reverse();
  if (!waiting.length) { // decided elsewhere (the terminal, another tab): just carry on
    await post(`/tasks/${taskId}/resume`);
    onResumed();
  }
  for (const action of waiting) {
    const card = proposalCard(action, (result) => {
      card.replaceWith(el("p", "decided", `${ACTION_STATUS[result.status]?.[0] || result.status}：${result.path}`));
      if (result.task_resumed) onResumed();
    });
    box.append(card);
  }
  return box;
}

function historyRow(action, refresh) {
  const row = el("li", "action-row");
  const head = el("div", "action-head");
  const what = el("div", "what");
  what.append(el("b", "", title(action)), el("small", "", `${folderName(action.workspace_root)} · ${clock(action.updated)}`
    + `${action.decided_by ? ` · ${action.decided_by}` : ""}`));
  const detail = el("div", "action-detail");
  detail.hidden = true;
  const problem = el("p", "problem");
  const show = button("ghost", "查看改动", async () => {
    detail.hidden = !detail.hidden;
    if (detail.hidden || detail.childElementCount) return;
    const full = await api(`/actions/${action.id}`);
    const trail = el("ol", "audit");
    for (const entry of full.audit) trail.append(el("li", "", `${clock(entry.at)} ${entry.type.replace("action.", "")}`));
    detail.append(diffBlock(full.diff, full.diff_truncated), trail);
  });
  const run = async (work) => {
    problem.textContent = "";
    try { await work(); refresh(); } catch (error) { problem.textContent = `没有成功：${error.message}`; }
  };
  head.append(what, badge(action), show);
  if (action.status === "verified") {
    const undo = button("ghost warn", "撤销", () => { // second click confirms; no native dialog
      if (undo.dataset.armed) run(() => post(`/actions/${action.id}/rollback`));
      else { undo.dataset.armed = "1"; undo.textContent = "确认撤销？"; }
    }, `把 ${action.path} 恢复成修改前的样子`);
    head.append(undo);
  }
  if (action.status === "proposed") {
    head.append(button("primary", "批准", () => run(() => decide(action, true))),
      button("ghost", "拒绝", () => run(() => decide(action, false))));
  }
  row.append(head, problem, detail);
  return row;
}

export async function renderActions() {
  const box = el("div", "page");
  const refresh = button("ghost", "刷新", () => renderActions());
  const bar = el("div", "page-actions");
  bar.append(refresh);
  const list = el("ul", "action-list");
  box.append(el("div", "eyebrow", "Workspace actions"), el("h1", "", "文件操作"),
    el("p", "lead", "Agent 只能提议修改。每一处都要你看过改动、点了批准才写入；写入后回读核对，可以撤销。"),
    bar, list);
  $("view").replaceChildren(box);
  const actions = await api("/actions?limit=200");
  if (!actions.length) list.append(el("li", "empty-hint", "还没有文件修改。在对话里让 Agent 改文件，提议会出现在这里。"));
  for (const action of actions) list.append(historyRow(action, () => renderActions()));
}
