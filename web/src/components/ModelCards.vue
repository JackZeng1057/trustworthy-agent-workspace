<script setup lang="ts">
// Each configured model: where it runs, its window, and its record per kind of task.
import { onMounted, ref } from "vue";
import { api } from "../api";
import { tokens } from "../format";
import InfoRows from "./InfoRows.vue";

interface Model { id: string; location: string; context_limit_tokens: number; tool_calling: string; healthy: boolean;
  evals: { category: string; samples: number; completion_rate: number; mean_quality: number | null; utility: number }[];
  regret: Record<string, number> }
const KINDS: Record<string, string> = { chat: "闲聊问答", workspace_read: "读工作区", workspace_write: "改工作区" };
const data = ref<{ default: string; models: Model[] } | null>(null);
const problem = ref(false);
onMounted(async () => { try { data.value = await api("/models"); } catch { problem.value = true; } });

function tags(m: Model, isDefault: boolean): string {
  const out = [m.location === "local" ? "本机" : "云端", `上下文 ${tokens(m.context_limit_tokens)}`];
  if (isDefault) out.push("默认");
  if (m.tool_calling !== "supported") out.push("不支持工具");
  if (!m.healthy) out.push("暂时不可用");
  return out.join(" · ");
}
function lines(m: Model): [string, string][] {
  const out: [string, string][] = m.evals.map((e) => [KINDS[e.category] || e.category,
    `${e.samples} 次${e.samples < 5 ? "（不满 5 次，暂不参与选择）" : ""} · 完成 ${Math.round(e.completion_rate * 100)}%`
    + ` · ${e.mean_quality === null ? "没人评过" : `好评 ${Math.round(e.mean_quality * 100)}%`} · 综合分 ${e.utility.toFixed(2)}`]);
  for (const [kind, value] of Object.entries(m.regret)) if (value > 0) out.push([`${KINDS[kind]}的差距`, `比最好的模型低 ${value.toFixed(2)} 分`]);
  return out;
}
</script>

<template>
  <div class="grid">
    <p v-if="problem" class="problem">读不到模型列表。</p>
    <section v-for="m in data?.models || []" :key="m.id" class="card">
      <h2>{{ m.id }}</h2>
      <p class="muted-line">{{ tags(m, m.id === data?.default) }}</p>
      <InfoRows v-if="lines(m).length" :rows="lines(m)" />
      <p v-else class="muted-line">还没有运行记录。</p>
    </section>
  </div>
</template>
