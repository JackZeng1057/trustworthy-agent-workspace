// Project files: browse a workspace and preview text files (read-only).
import { api } from "./api.js";
import { $, button, bytes, el, folderName, icon, stored } from "./dom.js";
import { renderMarkdown } from "./markdown.js";
import { state } from "./state.js";

export async function renderFiles() {
  const roots = state.info.workspaces;
  const box = el("div", "page");
  box.append(el("div", "eyebrow", "Project files"), el("h1", "", "项目文件"),
    el("p", "lead", "浏览工作区里 Agent 能读到的文本文件，查看内容（只读）。"));
  if (!roots.length) {
    box.append(el("div", "notice", "没有配置工作区白名单。启动 taw-api 时设置 TAW_PY_WORKSPACES 后，这里才有文件。"));
    $("view").replaceChildren(box);
    return;
  }
  const remembered = stored("local", "taw-files-root");
  const root = roots.includes(remembered) ? remembered : roots[0];
  const bar = el("div", "files-bar");
  const select = el("select");
  for (const r of roots) select.append(new Option(folderName(r), r));
  select.value = root;
  select.addEventListener("change", () => { stored("local", "taw-files-root", select.value); renderFiles(); });
  bar.append(el("span", "", "当前项目"), select, el("span", "path mono", root));
  const list = el("ul");
  const filter = el("input");
  filter.type = "search";
  filter.placeholder = "筛选文件…";
  const side = el("div", "file-list");
  side.append(filter, list);
  const preview = el("div", "preview");
  preview.append(placeholder("选择一个文件", "支持预览 256 KB 以内的文本文件。"));
  const panes = el("div", "files");
  panes.append(side, preview);
  box.append(bar, panes);
  $("view").replaceChildren(box);
  let files;
  try {
    ({ files } = await api(`/ui/files?workspace=${encodeURIComponent(root)}`));
  } catch (error) {
    preview.replaceChildren(placeholder("打不开这个工作区", error.message));
    return;
  }
  const show = () => {
    const needle = filter.value.trim().toLowerCase();
    const shown = files.filter((f) => f.path.toLowerCase().includes(needle));
    list.replaceChildren(...shown.map((f) => fileRow(f, root, preview, list)));
    if (!shown.length) list.append(el("li", "", needle ? "没有匹配的文件" : "这个工作区没有可读的文本文件"));
  };
  filter.addEventListener("input", show);
  show();
}

function fileRow(f, root, preview, list) {
  const item = el("li");
  const open = button("", [icon("file", 14), el("span", "", f.path), el("small", "", bytes(f.bytes))], async () => {
    list.querySelectorAll("button.active").forEach((b) => b.classList.remove("active"));
    open.classList.add("active");
    await showFile(root, f.path, preview);
  });
  open.title = f.path;
  item.append(open);
  return item;
}

async function showFile(root, path, preview) {
  preview.replaceChildren(el("p", "", "读取中…"));
  let data;
  try {
    data = await api(`/ui/file?workspace=${encodeURIComponent(root)}&path=${encodeURIComponent(path)}`);
  } catch (error) {
    preview.replaceChildren(placeholder("读不了这个文件", error.message));
    return;
  }
  const head = el("div", "head");
  head.append(el("span", "mono", data.path), el("span", "", `${bytes(data.bytes)}${data.truncated ? " · 只显示前 256 KB" : ""}`));
  const content = path.toLowerCase().endsWith(".md") ? el("div", "answer") : el("pre", "mono");
  if (content.tagName === "PRE") content.textContent = data.text;
  else content.append(renderMarkdown(data.text));
  preview.replaceChildren(head, content);
  preview.scrollTop = 0;
}

function placeholder(title, text) {
  const box = el("div", "placeholder");
  const inner = el("div");
  inner.append(icon("file", 28), el("p", "", title), el("small", "", text));
  box.append(inner);
  return box;
}
