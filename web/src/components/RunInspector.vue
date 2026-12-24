<script setup lang="ts">
// Right-hand drawer: details of one run, read from its events; refreshed when it settles.
import { ref, watch } from "vue";
import { api, errorText } from "../api";
import { percent, statusText, tokens } from "../format";
import { t } from "../i18n";
import { app } from "../stores/app";
import { events } from "../stores/chat";
import AppIcon from "./AppIcon.vue";

interface Inspect {
  task_id: string;
  status: string;
  error?: string;
  model?: string;
  routing?: { candidates: number; adaptive: boolean; shadow_model: string; explanation: string };
  counters?: Record<string, number>;
  tools_used: Record<string, number>;
  offered_tools: string[];
  failed_tools: number;
  context: { limit: number; last_input_tokens: number };
  history_turns: number;
  recalled_memories?: number;
  cleared_results: number;
  compactions: number;
  seconds?: number;
  workspace?: string;
}

const data = ref<Inspect | null>(null);
const problem = ref("");

async function load(taskId: string | null) {
  data.value = null;
  problem.value = "";
  if (!taskId) return;
  try {
    const found = await api<Inspect>(`/ui/tasks/${taskId}/inspect`);
    if (app.inspecting === taskId) data.value = found;
  } catch (error) {
    problem.value = errorText(error);
  }
}
watch(() => app.inspecting, load, { immediate: true });
watch(() => events.settled, () => { if (events.lastSettled === app.inspecting) void load(app.inspecting); });

function routingNote(r?: Inspect["routing"]): string {
  if (!r || r.candidates < 2) return "";
  if (r.adaptive)
    return t(`Measured results changed the pick (the rules chose ${r.shadow_model})`, `实测战绩改变了选择（规则原本选 ${r.shadow_model}）`);
  return r.explanation.includes("user preference") ? t("Pinned by you", "你固定的")
    : t(`Picked automatically from ${r.candidates}`, `从 ${r.candidates} 个里自动选的`);
}

function metrics(d: Inspect): [string, string, string?][] {
  const c = d.counters || {};
  const share = d.context.limit ? percent(d.context.last_input_tokens, d.context.limit) : "—";
  const last = `${tokens(d.context.last_input_tokens)} / ${tokens(d.context.limit)}`;
  const notes = d.recalled_memories ?? 0;
  return [
    [t("Model", "模型"), d.model || app.info?.model || "—", routingNote(d.routing)],
    [t("Model calls", "模型调用"), String(c.model_calls ?? 0)],
    [t("Input tokens", "输入 Token"), tokens(c.input_tokens), t("All calls together", "所有调用合计")],
    [t("Output tokens", "输出 Token"), tokens(c.output_tokens)],
    [t("Cached input tokens", "缓存命中 Token"), tokens(c.cached_input_tokens)],
    [t("Cache hit rate", "缓存命中率"), percent(c.cached_input_tokens, c.input_tokens),
      t("Cached input costs much less", "命中部分便宜很多")],
    [t("Tool calls", "工具调用"), String(c.tool_calls ?? 0),
      d.failed_tools ? t(`${d.failed_tools} failed`, `${d.failed_tools} 次失败`) : t("None failed", "没有失败")],
    [t("Context used", "上下文占比"), share, t(`Last call ${last}`, `最后一次 ${last}`)],
    [t("Earlier turns", "带上的前文"), t(`${d.history_turns} turns`, `${d.history_turns} 轮`),
      t("Questions and answers only", "只带问题和回答")],
    [t("Notes recalled", "带上的记忆"), t(`${notes} notes`, `${notes} 条`), t("Ones you approved", "你批准过的")],
    [t("Old results folded", "收起旧结果"), String(d.cleared_results),
      t(`${d.compactions} compactions`, `${d.compactions} 次整理`)],
    [t("Time", "用时"), d.seconds ? t(`${d.seconds} s`, `${d.seconds} 秒`) : "—"],
    [t("Workspace", "工作区"), d.workspace ? d.workspace.split("/").pop() || "" : t("None", "不使用")],
  ];
}
</script>

<template>
  <aside class="drawer" :aria-label="t('Run details', '运行详情')">
    <div class="drawer-head">
      <div><h2>{{ t("Run details", "运行详情") }}</h2>
        <small>{{ problem ? t("Cannot open", "打不开") : data ? statusText(data.status, data.error) : t("Loading…", "加载中…") }}</small></div>
      <button type="button" class="icon-btn" :title="t('Close run details', '关闭运行详情')"
              :aria-label="t('Close run details', '关闭运行详情')" @click="app.inspecting = null">
        <AppIcon name="close" /></button>
    </div>
    <div class="drawer-body">
      <p v-if="problem" class="muted">{{ problem }}</p>
      <template v-if="data">
        <div class="section">
          <h3>{{ t("Tools", "工具") }}</h3>
          <p class="muted">{{ Object.keys(data.tools_used).length ? t("Used this time:", "本次用到：")
            : t("No tools were called; it answered directly.", "本次没有调用工具，直接回答。") }}</p>
          <div v-if="Object.keys(data.tools_used).length" class="chips">
            <span v-for="(count, name) in data.tools_used" :key="name" class="chip">
              {{ count > 1 ? `${name} ×${count}` : name }}</span>
          </div>
          <p class="muted">{{ t(`${data.offered_tools.length} available:`, `可用 ${data.offered_tools.length} 个：`) }}</p>
          <div class="chips"><span v-for="name in data.offered_tools" :key="name" class="chip plain">{{ name }}</span></div>
        </div>
        <div class="metrics">
          <div v-for="[k, v, note] in metrics(data)" :key="k" class="metric">
            <div class="k">{{ k }}</div><div class="v">{{ v }}</div><div v-if="note" class="note">{{ note }}</div>
          </div>
        </div>
        <p class="muted mono">{{ t("Task", "任务") }} {{ data.task_id }}</p>
      </template>
    </div>
  </aside>
</template>
