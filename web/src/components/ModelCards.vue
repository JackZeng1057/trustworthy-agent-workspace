<script setup lang="ts">
// Each configured model: where it runs, its window, and its record per kind of task.
import { onMounted, ref } from "vue";
import { api } from "../api";
import { tokens } from "../format";
import { t } from "../i18n";

interface Model { id: string; location: string; context_limit_tokens: number; tool_calling: string; healthy: boolean;
  evals: { category: string; samples: number; completion_rate: number; mean_quality: number | null; utility: number }[];
  regret: Record<string, number> }
const kinds = (): Record<string, string> => ({
  chat: t("Chat", "闲聊问答"), workspace_read: t("Reading the workspace", "读工作区"),
  workspace_write: t("Changing the workspace", "改工作区"),
});
const data = ref<{ default: string; models: Model[] } | null>(null);
const problem = ref(false);
onMounted(async () => { try { data.value = await api("/models"); } catch { problem.value = true; } });

function tags(m: Model, isDefault: boolean): string {
  const window = tokens(m.context_limit_tokens);
  const out = [m.location === "local" ? t("This computer", "本机") : t("Cloud", "云端"), t(`context ${window}`, `上下文 ${window}`)];
  if (isDefault) out.push(t("default", "默认"));
  if (m.tool_calling !== "supported") out.push(t("no tools", "不支持工具"));
  if (!m.healthy) out.push(t("unavailable for now", "暂时不可用"));
  return out.join(" · ");
}
function evalLine(e: Model["evals"][number]): string {
  const done = Math.round(e.completion_rate * 100);
  const score = e.utility.toFixed(2);
  const liked = e.mean_quality === null ? null : Math.round(e.mean_quality * 100);
  return t(
    `${e.samples} runs${e.samples < 5 ? " (under 5, not used for picking yet)" : ""} · ${done}% done`
      + ` · ${liked === null ? "not rated" : `${liked}% rated good`} · score ${score}`,
    `${e.samples} 次${e.samples < 5 ? "（不满 5 次，暂不参与选择）" : ""} · 完成 ${done}%`
      + ` · ${liked === null ? "没人评过" : `好评 ${liked}%`} · 综合分 ${score}`,
  );
}
function lines(m: Model): [string, string][] {
  const names = kinds();
  const out: [string, string][] = m.evals.map((e) => [names[e.category] || e.category, evalLine(e)]);
  for (const [kind, value] of Object.entries(m.regret)) {
    const gap = value.toFixed(2);
    if (value > 0) out.push([t(`${names[kind]}: gap`, `${names[kind]}的差距`), t(`${gap} below the best model`, `比最好的模型低 ${gap} 分`)]);
  }
  return out;
}
</script>

<template>
  <p v-if="problem" class="problem">{{ t("Cannot read the model list.", "读不到模型列表。") }}</p>
  <ul v-else class="group">
    <li v-for="m in data?.models || []" :key="m.id" class="row row-main">
      <div class="what"><b>{{ m.id }}</b><small>{{ tags(m, m.id === data?.default) }}</small>
        <small v-for="[k, v] in lines(m)" :key="k">{{ k }}{{ t(": ", "：") }}{{ v }}</small></div>
      <span v-if="!lines(m).length" class="badge">{{ t("No runs yet", "还没有运行记录") }}</span>
    </li>
  </ul>
</template>
