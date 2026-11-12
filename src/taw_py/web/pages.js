// Workbench pages: tools and diagnostics, capabilities and safety; helpers the settings pages share.
import { api } from "./api.js";
import { $, button, el, rows, tokens } from "./dom.js";
import { enterpriseCard } from "./enterprise.js";
import { state } from "./state.js";

export function page(eyebrow, title, lead, children) {
  const box = el("div", "page");
  box.append(el("div", "eyebrow", eyebrow), el("h1", "", title), el("p", "lead", lead), ...children);
  $("view").replaceChildren(box);
  return box;
}

export function card(title, children, extra) {
  const box = el("section", "card");
  const h = el("h2", "", title);
  if (extra) h.append(extra);
  box.append(h, ...children);
  return box;
}

export const yes = (flag, on, off) => {
  const badge = el("span", `badge ${flag ? "green" : "orange"}`, flag ? on : off);
  return badge;
};

export async function renderTools() {
  const info = state.info;
  const actions = el("div", "page-actions");
  actions.append(button("ghost", "刷新状态", () => renderTools()));
  const list = el("ul", "tool-list");
  page("Workbench", "工具与诊断", "与命令行共用同一套运行时：模型、工具、检索和 MCP。", [
    actions,
    gridOf([
      card("环境诊断", [rows([
        ["服务", yes(true, "正常", "")],
        ["模型", info.model],
        ["上下文上限", `${tokens(info.context_limit)} Token`],
        ["检索", info.search],
        ["上下文安全网", yes(info.compaction, "开启", "关闭")],
        ["MCP", `${info.mcp_tools} 个工具`],
        ["工作区白名单", `${info.workspaces.length} 个根目录`],
        ["访问口令", yes(info.token_required, "已启用", "未启用（仅本机）")],
      ])]),
      card("工具目录", [list]),
    ]),
  ]);
  const tools = await api("/ui/tools");
  for (const t of tools) {
    const item = el("li");
    const name = el("div", "name");
    name.append(el("span", "", t.name), yes(t.read_only, "只读", "可能有副作用"));
    item.append(name, el("p", "", `${t.source === "mcp" ? "MCP · " : ""}${t.description}`));
    list.append(item);
  }
}

export function gridOf(cards) {
  const grid = el("div", "grid");
  grid.append(...cards);
  return grid;
}

function fact(k, v) {
  const box = el("div");
  box.append(el("div", "k", k), el("div", "v", v));
  return box;
}

export function renderSafety() {
  const info = state.info;
  const facts = el("div", "facts");
  facts.append(fact("Model", info.model), fact("Provider", info.provider.host || "—"),
    fact("Protocol", "OpenAI 兼容接口"), fact("Transport", info.provider.https ? "HTTPS" : "HTTP（仅限本机）"),
    fact("Context", `${tokens(info.context_limit)} Token`), fact("Search", info.search));
  const bullets = el("ul", "bullets");
  const points = [
    ["不可信内容分区", "用户问题、文件内容和工具结果都只当数据，不能改写系统规则。"],
    ["改文件要你批准", "Agent 只能提议修改：你看过改动、点了批准才写入，写完回读核对，可以撤销；它不能批准自己的提议，也不执行命令。"],
    ["记忆要你同意", "Agent 只能提议记住什么；你看过原文、点了记住才生效，随时可以忘掉。像密钥的内容不会被记住。"],
    ["工作区白名单", `只能用 TAW_PY_WORKSPACES 下的目录（现在 ${info.workspaces.length} 个），符号链接逃逸会被拒绝。`],
    ["访问口令", info.token_required ? "已启用：除健康检查外都要口令。" : "未启用：服务只监听本机地址。"],
    ["MCP 隔离", "默认按有副作用处理；服务器拿不到模型密钥。"],
    ["网页", "模型和文件的文字只当文字显示；页面只加载本站脚本，禁止被嵌入。"],
    ["上下文安全网", info.compaction ? "上下文快满时才收起旧的只读结果，模型没看过的不收。" : "已关闭。"],
  ];
  for (const [k, v] of points) {
    const li = el("li");
    li.append(el("b", "", `${k}：`), v);
    bullets.append(li);
  }
  page("Runtime", "能力与安全", "模型、工具和安全边界都在这里检查。", [
    card("当前使用的大模型", [facts]),
    card("安全边界", [bullets]),
    enterpriseCard(),
  ]);
}

const KINDS = { chat: "闲聊问答", workspace_read: "读工作区", workspace_write: "改工作区" };

function modelCard(model, isDefault) {
  const tags = [model.location === "local" ? "本机" : "云端", `上下文 ${tokens(model.context_limit_tokens)}`];
  if (isDefault) tags.push("默认");
  if (model.tool_calling !== "supported") tags.push("不支持工具");
  if (!model.healthy) tags.push("暂时不可用");
  const lines = model.evals.map((e) => [KINDS[e.category] || e.category,
    `${e.samples} 次${e.samples < 5 ? "（不满 5 次，暂不参与选择）" : ""} · 完成 ${Math.round(e.completion_rate * 100)}%`
    + ` · ${e.mean_quality === null ? "没人评过" : `好评 ${Math.round(e.mean_quality * 100)}%`} · 综合分 ${e.utility.toFixed(2)}`]);
  for (const [kind, value] of Object.entries(model.regret)) {
    if (value > 0) lines.push([`${KINDS[kind]}的差距`, `比最好的模型低 ${value.toFixed(2)} 分`]);
  }
  return card(model.id, [el("p", "muted-line", tags.join(" · ")),
    lines.length ? rows(lines) : el("p", "muted-line", "还没有运行记录。")]);
}

export async function modelCards(holder) {
  const data = await api("/models");
  holder.replaceChildren(...data.models.map((m) => modelCard(m, m.id === data.default)));
}
