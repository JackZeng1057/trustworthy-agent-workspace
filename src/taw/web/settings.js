// Settings the page may change (agent.md 5.13): MCP servers and the model provider.
// The API key is write-only: the page never receives it, and a new address needs it again.
import { api } from "./api.js";
import { button, el, folderName, icon, rows, tokens } from "./dom.js";
import { card, gridOf, modelCards, page, yes } from "./pages.js";
import { state } from "./state.js";

const send = (method, path, body) => api(path, { method, body: body ? JSON.stringify(body) : undefined });
const split = (text) => text.split(/[,，\s]+/).map((s) => s.trim()).filter(Boolean);

function input(label, value = "", attrs = {}) {
  const box = el("label", "field edit");
  const control = el(attrs.rows ? "textarea" : "input");
  Object.assign(control, { value, ...attrs });
  control.setAttribute("aria-label", label);
  box.append(el("span", "", label), control);
  box.input = control;
  return box;
}

async function refreshInfo() {
  state.info = await api("/ui/info");
}

function serverRow(server, refresh) {
  const row = el("li", "action-row");
  const head = el("div", "action-head");
  const what = el("div", "what");
  const status = server.error ? `连接失败：${server.error}` : server.connected ? `已连接 · ${server.tools.length} 个工具` : "未连接";
  what.append(el("b", "", server.name), el("small", "", `${server.command} · ${server.args} 个参数 · ${status}`));
  const remove = button("ghost warn", "删除", async () => { // second click confirms
    if (!remove.dataset.armed) { remove.dataset.armed = "1"; remove.textContent = "确认删除？"; return; }
    await send("DELETE", `/ui/config/mcp/${server.name}`);
    await refreshInfo();
    refresh();
  }, "从 mcp.json 删除并断开");
  head.append(what, yes(!server.error && server.connected, server.read_only ? "只读" : "可能有副作用", "未连接"), remove);
  row.append(head);
  if (server.tools.length) row.append(el("p", "muted-line", server.tools.join("、")));
  return row;
}

function serverForm(refresh) {
  const form = el("form", "memory-form");
  const name = input("名字（小写字母、数字、- 和 _）", "", { maxLength: 32, required: true });
  const command = input("命令（如 npx，或绝对路径；保存时解析成绝对路径）", "", { maxLength: 1000, required: true });
  const args = input("参数（每行一个）", "", { rows: 3 });
  const readOnly = el("label", "memory-toggle");
  const box = el("input");
  box.type = "checkbox";
  readOnly.append(box, "这个服务只读（确认它不会改东西再勾）");
  const problem = el("p", "problem");
  const save = button("primary", "保存并连接", null);
  save.type = "submit";
  form.append(name, command, args, readOnly, save, problem);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    problem.textContent = "";
    save.disabled = true;
    try {
      const lines = args.input.value.split("\n").map((s) => s.trim()).filter(Boolean);
      await send("PUT", `/ui/config/mcp/${name.input.value.trim()}`,
        { command: command.input.value.trim(), args: lines, read_only: box.checked });
      await refreshInfo();
      refresh();
    } catch (error) {
      problem.textContent = `没有保存：${error.message}`;
      save.disabled = false;
    }
  });
  return form;
}

export async function renderMcp() {
  const refresh = () => renderMcp();
  const list = el("ul", "action-list");
  const where = el("p", "muted-line");
  page("Model Context Protocol", "MCP 服务配置", "外部工具通过 MCP 接入。在这里添加或删除，保存后立即重新连接，不用重启。", [
    gridOf([card("已配置的服务", [where, list], button("icon-btn", icon("refresh", 14), refresh, "刷新")),
      card("添加或替换一个服务", [serverForm(refresh),
        el("div", "notice", "保存会在这台电脑上启动这个程序。只添加你信任的服务；默认把它的工具当成可能有副作用。"),
        el("div", "notice calm", "服务器只拿到最少的环境变量，看不到模型的 API Key；参数和环境变量不会显示在页面上。")])]),
  ]);
  const data = await api("/ui/config/mcp");
  where.textContent = `配置文件：${data.file}`;
  if (!data.servers.length) list.append(el("li", "empty-hint", "还没有 MCP 服务。"));
  for (const server of data.servers) list.append(serverRow(server, refresh));
}

function providerForm(data, refresh) {
  const form = el("form", "memory-form");
  const ids = data.models.map((m) => m.id);
  const url = input("Base URL", data.base_url, { maxLength: 500 });
  const key = input(data.key_saved_here ? "API Key（已保存，留空不改）" : "API Key（留空沿用现在的）", "", { type: "password", maxLength: 500, autocomplete: "off" });
  const models = input("模型（逗号隔开）", ids.join(", "), { maxLength: 2000 });
  const fallback = input("默认模型", data.default_model, { maxLength: 200 });
  const limit = input("上下文上限（Token）", String(data.models[0]?.context_limit_tokens || ""), { type: "number", min: 1000 });
  const images = input("能看图片的模型（逗号隔开）", data.models.filter((m) => m.images === "supported").map((m) => m.id).join(", "));
  const documents = input("能读 PDF 的模型（逗号隔开）", data.models.filter((m) => m.documents === "supported").map((m) => m.id).join(", "));
  const problem = el("p", "problem");
  const save = button("primary", "保存并切换", null);
  save.type = "submit";
  form.append(url, key, models, fallback, limit, images, documents, save, problem);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    problem.textContent = "";
    save.disabled = true;
    const body = { base_url: url.input.value.trim(), models: split(models.input.value),
      default_model: fallback.input.value.trim(), with_images: split(images.input.value),
      with_documents: split(documents.input.value) };
    if (key.input.value) body.api_key = key.input.value;
    if (limit.input.value) body.context_limit = Number(limit.input.value);
    try {
      await send("PUT", "/ui/config/provider", body);
      await refreshInfo();
      refresh();
    } catch (error) {
      problem.textContent = `没有保存：${error.message}`;
      save.disabled = false;
    }
  });
  return form;
}

export async function renderProvider() {
  const refresh = () => renderProvider();
  const settings = el("div");
  const models = el("div", "grid");
  modelCards(models).catch(() => models.append(el("p", "problem", "读不到模型列表。")));
  page("Local Provider", "模型服务配置", "改完保存立即生效，不用重启。密钥只写不读：页面和接口都拿不到它。", [
    card("当前设置", [settings]), el("h2", "section-title", "可用模型与战绩"),
    el("p", "lead", "自动选模型：先按硬条件筛掉不合适的，再按规则打分；同类任务攒够 5 次记录后，实测战绩也计入。"), models]);
  const data = await api("/ui/config/provider");
  settings.append(rows([["Base URL", data.base_url || "—"], ["默认模型", data.default_model],
    ["上下文上限", `${tokens(state.info.context_limit)} Token`],
    ["工作区白名单", state.info.workspaces.map(folderName).join("、") || "未配置（只能不带工作区提问）"]]));
  if (!data.configured) {
    settings.append(el("div", "notice", "这个服务用的是程序里直接给的模型（比如测试或演示），不能在这里改。"));
    return;
  }
  if (data.overridden.length) {
    settings.append(el("div", "notice", `这些设置由环境变量固定，这里改了也不生效：${data.overridden.join("、")}`));
  }
  settings.append(providerForm(data, refresh), el("div", "notice calm",
    `保存到 ${data.file}（只有你能读）；不会改 ~/.taw/config.env（模型密钥文件，只读）。换 Base URL 时必须重新填 API Key，免得密钥被发到别的地址。`));
}
