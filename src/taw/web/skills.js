// Skills: the "想加技能" cards under an answer, and the "技能" page (packs, approved skills,
// workspace skills, review, write your own). An approval sends back the hash of the text
// shown, so only that text takes effect.
import { api, post } from "./api.js";
import { $, button, clock, el, folderName } from "./dom.js";
import { state } from "./state.js";

const STATUS = { active: ["生效中", "green"], superseded: ["旧版本", ""], revoked: ["已撤销", ""] };

function decide(proposal, approve) {
  const base = `/skills/proposals/${proposal.id}`;
  return approve ? post(`${base}/approve`, { proposal_hash: proposal.proposal_hash }) : post(`${base}/reject`);
}

// One skill the agent wants added or changed: the full text, why, yes or no.
function proposalCard(proposal, onDecided) {
  const card = el("section", "memory-card");
  const head = el("div", "memory-head");
  const change = proposal.replaces ? `改成第 ${proposal.replaces + 1} 版` : "新技能";
  head.append(el("span", "badge orange", `想加技能 · ${proposal.name} · ${change}`));
  const problem = el("p", "problem");
  const yes = button("primary", "采用", () => act(true));
  const no = button("ghost", "不要", () => act(false));
  const bar = el("div", "approval-actions");
  bar.append(yes, no, el("span", "note", `起因：${proposal.reason}。采用后，合适的任务会带上它；随时可以在「技能」里撤销。`));
  card.append(head, el("p", "memory-text", `${proposal.title}：${proposal.description}`),
    el("pre", "skill-text", proposal.instructions), bar, problem);
  async function act(approve) {
    yes.disabled = no.disabled = true;
    problem.textContent = "";
    try {
      await decide(proposal, approve);
      onDecided(approve);
    } catch (error) {
      yes.disabled = no.disabled = false;
      problem.textContent = `没有成功：${error.message}`;
    }
  }
  return card;
}

// Cards for what a finished task proposed and nobody decided yet.
export async function skillCards(taskId) {
  const box = el("div", "approvals");
  const waiting = await api(`/skills/proposals?task_id=${taskId}&status=proposed`);
  for (const proposal of waiting.reverse()) {
    const card = proposalCard(proposal, (kept) => {
      card.replaceWith(el("p", "decided", `${kept ? "已采用" : "没有采用"}：${proposal.name}`));
    });
    box.append(card);
  }
  return box;
}

function packRow(pack, refresh) {
  const row = el("li", "action-row");
  const head = el("div", "action-head");
  const what = el("div", "what");
  const industry = pack.industry ? ` · 行业包 ${pack.industry} v${pack.version}` : "";
  what.append(el("b", "", `${pack.title}（${pack.id}${industry}）`),
    el("small", "", `${pack.description} 技能：${pack.skills.map((s) => s.title).join("、")}`));
  const flip = button("ghost", pack.enabled ? "停用" : "启用", async () => {
    await post(`/skills/packs/${pack.id}`, { enabled: !pack.enabled });
    refresh();
  }, pack.enabled ? "以后的任务不再从这个包里挑技能" : "以后的任务可以从这个包里挑技能");
  head.append(what, el("span", `badge ${pack.enabled ? "green" : ""}`, pack.enabled ? "启用" : "停用"), flip);
  row.append(head);
  return row;
}

function versionRow(skill, refresh) {
  const row = el("li", "action-row");
  const head = el("div", "action-head");
  const what = el("div", "what");
  const [label, tone] = STATUS[skill.status] || [skill.status, ""];
  what.append(el("b", "", `${skill.name} · ${skill.title}`),
    el("small", "", `第 ${skill.version} 版 · ${skill.description} · ${clock(skill.created)}`));
  head.append(what, el("span", `badge ${tone}`, label));
  if (skill.status === "active") {
    const undo = button("ghost warn", "撤销这一版", async () => { // second click confirms
      if (!undo.dataset.armed) { undo.dataset.armed = "1"; undo.textContent = "确认撤销？"; return; }
      await post(`/skills/${skill.name}/revoke`);
      refresh();
    }, "停用当前版本；有上一版时自动回到上一版");
    head.append(undo);
  }
  row.append(head, el("pre", "skill-text", skill.instructions));
  return row;
}

function field(tag, label, attrs) {
  const input = el(tag);
  Object.assign(input, attrs);
  input.setAttribute("aria-label", label);
  input.placeholder = label;
  return input;
}

function writeForm(refresh) {
  const form = el("form", "memory-form");
  const name = field("input", "名字（英文小写和短横线，如 weekly-report）", { maxLength: 48, pattern: "[a-z0-9][a-z0-9-]{1,47}" });
  const title = field("input", "标题，如：写周报", { maxLength: 80 });
  const about = field("input", "什么时候用", { maxLength: 300 });
  const how = field("textarea", "具体做法（一步一步写清楚）", { maxLength: 2000, rows: 4 });
  const words = field("input", "关键词，用空格隔开（问题里出现时会带上它）", { maxLength: 300 });
  const problem = el("p", "problem");
  const save = button("primary", "保存技能", null);
  save.type = "submit";
  form.append(name, title, about, how, words, save, problem);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    problem.textContent = "";
    try {
      await post("/skills", { name: name.value.trim(), title: title.value.trim(), description: about.value.trim(),
        instructions: how.value.trim(), keywords: words.value.split(/\s+/).filter(Boolean) });
      refresh();
    } catch (error) {
      problem.textContent = `没有保存：${error.message}`;
    }
  });
  return form;
}

function projectList(found, workspace) {
  const list = el("ul", "action-list");
  if (!workspace) list.append(el("li", "empty-hint", "选了工作区才会显示项目自带的技能和规则。"));
  else if (!found.project.length && !found.rules.sources.length) {
    list.append(el("li", "empty-hint", `${folderName(workspace)} 里没有 SKILL.md、AGENT.md 或 .agent/rules/*.md。`));
  }
  for (const source of found.rules.sources) {
    list.append(el("li", "action-row", `项目规则 · ${source}（这个工作区的每个任务都会带上）`));
  }
  for (const skill of found.project) list.append(el("li", "action-row", `${skill.name} · ${skill.origin} · ${skill.description}`));
  return list;
}

export async function renderSkills() {
  const refresh = () => renderSkills();
  const workspace = state.current?.workspace || state.workspace || state.info?.workspaces?.[0] || "";
  const box = el("div", "page");
  const waitingList = el("div", "approvals");
  const packs = el("ul", "action-list");
  const mine = el("ul", "action-list");
  box.append(el("div", "eyebrow", "Capability packs · Skill review"), el("h1", "", "技能"),
    el("p", "lead", "每个任务按问题挑最合适的技能（最多 3 个，合计不超过 3000 字）。Agent 只能提议新技能，你采用了才生效；改过的技能可以撤销回上一版。"),
    el("h2", "section-title", "等你决定"), waitingList, el("h2", "section-title", "内置能力包"), packs,
    el("h2", "section-title", "你采用的技能"), mine, writeForm(refresh));
  $("view").replaceChildren(box);
  const query = workspace ? `?workspace=${encodeURIComponent(workspace)}` : "";
  const [waiting, found] = await Promise.all([api("/skills/proposals?status=proposed"), api(`/skills${query}`)]);
  if (!waiting.length) waitingList.append(el("p", "decided", "没有等你决定的技能。"));
  for (const proposal of waiting) waitingList.append(proposalCard(proposal, refresh));
  for (const pack of found.packs) packs.append(packRow(pack, refresh));
  if (!found.versions.length) mine.append(el("li", "empty-hint", "还没有。下面可以自己写一个，或者在对话里让 Agent 提议。"));
  for (const skill of found.versions) mine.append(versionRow(skill, refresh));
  box.append(el("h2", "section-title", `项目自带${workspace ? `（${folderName(workspace)}）` : ""}`), projectList(found, workspace));
}
