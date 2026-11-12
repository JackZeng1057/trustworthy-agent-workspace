// Attachments in the message box: a paperclip that uploads files, and chips for what
// goes with the next question. The server checks each file and keeps it by SHA-256.
import { post } from "./api.js";
import { button, el, icon } from "./dom.js";
import { state } from "./state.js";

const MAX_FILES = 4;
const ACCEPT = ".txt,.md,.log,.csv,.json,.yaml,.yml,.toml,.xml,.html,.py,.js,.ts,.sql,.ini,.png,.jpg,.jpeg,.webp,.pdf";

function base64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1] || "");
    reader.onerror = () => reject(new Error("读不了这个文件"));
    reader.readAsDataURL(file);
  });
}

// The paperclip and the chips; `changed` redraws whatever depends on the list.
export function attachments(changed) {
  const wrap = el("div", "attachments");
  const input = el("input");
  input.type = "file";
  input.multiple = true;
  input.accept = ACCEPT;
  input.hidden = true;
  const problem = el("span", "problem");
  const clip = button("ghost icon-only", icon("clip", 15), () => input.click(), "附加文件（文本或 PNG / JPEG / WebP 图片，最多 4 个）");
  clip.type = "button";
  const chips = el("span", "chips");
  const draw = () => {
    chips.replaceChildren(...state.files.map((file, index) => {
      const chip = el("span", "chip", `${{ image: "🖼", document: "📕" }[file.kind] || "📄"} ${file.name}`);
      const remove = button("chip-x", "×", () => { state.files.splice(index, 1); draw(); changed(); }, `不附 ${file.name}`);
      remove.type = "button";
      chip.append(remove);
      return chip;
    }));
    clip.disabled = state.files.length >= MAX_FILES;
  };
  input.addEventListener("change", async () => {
    problem.textContent = "";
    for (const file of [...input.files].slice(0, MAX_FILES - state.files.length)) {
      try {
        const saved = await post("/attachments", { name: file.name, content_base64: await base64(file) });
        if (!state.files.some((f) => f.sha256 === saved.sha256)) state.files.push(saved);
      } catch (error) {
        problem.textContent = `${file.name} 没附上：${error.message}`;
      }
    }
    input.value = "";
    draw();
    changed();
  });
  wrap.append(input, clip, chips, problem);
  wrap.redraw = draw;
  draw();
  return wrap;
}

// What a question carries: names and hashes only; the server rebuilds the rest.
export function takeFiles() {
  const refs = state.files.map(({ name, sha256 }) => ({ name, sha256 }));
  state.files = [];
  return refs;
}
