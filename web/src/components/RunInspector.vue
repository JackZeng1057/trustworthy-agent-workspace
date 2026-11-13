<script setup lang="ts">
// Right-hand drawer: details of one run, read from its events; refreshed when it settles.
import { ref, watch } from "vue";
import { api, errorText } from "../api";
import { percent, STATUS, tokens } from "../format";
import { app } from "../stores/app";
import { events } from "../stores/chat";
import AppIcon from "./AppIcon.vue";

interface Inspect {
  task_id: string;
  status: string;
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
  if (r.adaptive) return `实测战绩改变了选择（规则原本选 ${r.shadow_model}）`;
  return r.explanation.includes("user preference") ? "你固定的" : `从 ${r.candidates} 个里自动选的`;
}

function metrics(d: Inspect): [string, string, string?][] {
  const c = d.counters || {};
  const share = d.context.limit ? percent(d.context.last_input_tokens, d.context.limit) : "—";
  return [
    ["模型", d.model || app.info?.model || "—", routingNote(d.routing)],
    ["模型调用", String(c.model_calls ?? 0)],
    ["输入 Token", tokens(c.input_tokens), "所有调用合计"],
    ["输出 Token", tokens(c.output_tokens)],
    ["缓存命中 Token", tokens(c.cached_input_tokens)],
    ["缓存命中率", percent(c.cached_input_tokens, c.input_tokens), "命中部分便宜很多"],
    ["工具调用", String(c.tool_calls ?? 0), d.failed_tools ? `${d.failed_tools} 次失败` : "没有失败"],
    ["上下文占比", share, `最后一次 ${tokens(d.context.last_input_tokens)} / ${tokens(d.context.limit)}`],
    ["带上的前文", `${d.history_turns} 轮`, "只带问题和回答"],
    ["带上的记忆", `${d.recalled_memories ?? 0} 条`, "你批准过的"],
    ["收起旧结果", String(d.cleared_results), `${d.compactions} 次整理`],
    ["用时", d.seconds ? `${d.seconds} 秒` : "—"],
    ["工作区", d.workspace ? d.workspace.split("/").pop() || "" : "不使用"],
  ];
}
</script>

<template>
  <aside class="drawer" aria-label="运行详情">
    <div class="drawer-head">
      <div><h2>运行详情</h2>
        <small>{{ problem ? "打不开" : data ? STATUS[data.status] || data.status : "加载中…" }}</small></div>
      <button type="button" class="icon-btn" title="关闭运行详情" aria-label="关闭运行详情" @click="app.inspecting = null">
        <AppIcon name="close" /></button>
    </div>
    <div class="drawer-body">
      <p v-if="problem" class="muted">{{ problem }}</p>
      <template v-if="data">
        <div class="section">
          <h3>工具</h3>
          <p class="muted">{{ Object.keys(data.tools_used).length ? "本次用到：" : "本次没有调用工具，直接回答。" }}</p>
          <div v-if="Object.keys(data.tools_used).length" class="chips">
            <span v-for="(count, name) in data.tools_used" :key="name" class="chip">
              {{ count > 1 ? `${name} ×${count}` : name }}</span>
          </div>
          <p class="muted">可用 {{ data.offered_tools.length }} 个：</p>
          <div class="chips"><span v-for="name in data.offered_tools" :key="name" class="chip plain">{{ name }}</span></div>
        </div>
        <div class="metrics">
          <div v-for="[k, v, note] in metrics(data)" :key="k" class="metric">
            <div class="k">{{ k }}</div><div class="v">{{ v }}</div><div v-if="note" class="note">{{ note }}</div>
          </div>
        </div>
        <p class="muted mono">任务 {{ data.task_id }}</p>
      </template>
    </div>
  </aside>
</template>
