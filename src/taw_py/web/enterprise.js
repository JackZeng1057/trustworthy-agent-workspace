// Enterprise status (agent.md 5.22.1): who you are here, what you may do, the organization
// policy and the latest recorded decisions. Read-only; tokens never reach the page.
import { api } from "./api.js";
import { el, rows } from "./dom.js";

const CODES = { allowed: "允许", unknown_member: "不是在册成员", permission_denied: "角色没有这项权限",
  policy_denied: "组织策略不允许", task_budget_exceeded: "预算超过上限" };

function decisionList(recent) {
  const list = el("ul", "bullets");
  for (const d of recent.slice(0, 10)) {
    const when = new Date(d.at * 1000).toLocaleString("zh-CN", { hour12: false });
    const li = el("li");
    li.append(el("b", "", `${d.allowed ? "允许" : "拒绝"}　`),
      `${when} · ${d.principal} · ${d.permission} · ${d.resource}`,
      d.allowed ? "" : `（${CODES[d.code] || d.code}${d.reason ? `：${d.reason}` : ""}）`);
    list.append(li);
  }
  return recent.length ? list : el("p", "lead", "还没有记录。");
}

function filled(box, s) {
  const p = s.policy;
  const you = s.you ? `${s.you.id}（${s.you.roles.join("、")}）` : "不是在册成员";
  box.append(rows([["组织", `${s.organization}（默认拒绝）`], ["你是", you],
    ["你的权限", s.you ? s.you.permissions.join("、") : "无"],
    ["成员", `在用 ${s.members.active} 人，停用 ${s.members.disabled} 人`],
    ["联网", p.external_network ? "允许" : "不允许"],
    ["MCP 服务", p.allowed_mcp_servers.join("、") || "无"],
    ["能力包", p.allowed_packs === null ? "全部内置包" : p.allowed_packs.join("、") || "无"],
    ["数据密级", p.allowed_data_classifications.join("、")],
    ["单个任务上限", `模型 ${p.max_task_budget.max_model_calls} 次、工具 ${p.max_task_budget.max_tool_calls} 次`],
    ["判定记录", `${s.decisions.total} 次，其中拒绝 ${s.decisions.denied} 次`]]),
  el("h3", "", "最近的判定"), decisionList(s.recent));
}

export function enterpriseCard() {
  const box = el("section", "card");
  box.append(el("h2", "", "企业权限"));
  api("/enterprise/status").then((s) => {
    if (!s.enabled) {
      box.append(el("p", "lead", "未开启：单人使用。放一个 ~/.taw-py/enterprise.json 即按角色和组织策略逐次判定（见 agent.md 5.22.1）。"));
      return;
    }
    filled(box, s);
  }).catch(() => box.append(el("p", "problem", "读不到企业状态。")));
  return box;
}
