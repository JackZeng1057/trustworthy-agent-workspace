// The "执行过程" card above an answer: one line per step, open while the task runs.
import { button, clock, el, icon } from "./dom.js";

const HEADLINE = {
  completed: "已完成操作 · 查看过程",
  failed: "执行失败 · 查看过程",
  budget_exceeded: "超出预算 · 查看过程",
  interrupted: "已中断 · 查看过程",
  awaiting_approval: "等你批准文件修改 · 查看过程",
};

export function traceCard(item) {
  const node = el("section", "trace");
  const head = button("trace-head", [], () => node.classList.toggle("open"));
  head.setAttribute("aria-label", "展开或收起执行过程");
  const list = el("ol");
  node.append(head, list);
  const update = () => {
    const running = item.status === "running";
    const latest = item.steps.filter((s) => s.kind !== "phase").at(-1);
    const text = running ? `正在处理${latest ? `：${latest.text}` : "…"}` : HEADLINE[item.status] || "查看过程";
    const chev = icon("chevron", 14);
    chev.classList.add("chev");
    head.replaceChildren(el("span", running ? "spinner" : `dot ${item.status}`), el("span", "", text),
      el("span", "count", `${item.steps.length} 个步骤`), chev);
  };
  for (const s of item.steps) list.append(stepRow(s));
  if (item.status === "running") node.classList.add("open");
  update();
  return {
    node,
    add(steps) {
      for (const s of steps) { item.steps.push(s); list.append(stepRow(s)); }
      update();
    },
  };
}

function stepRow(s) {
  const row = el("li", s.kind);
  const kindIcon = { failed: "alert", compacted: "fold", tool: "tools" }[s.kind] || "code";
  row.append(icon(kindIcon, 13), el("span", "text", s.text), el("time", "", clock(s.at)));
  return row;
}
