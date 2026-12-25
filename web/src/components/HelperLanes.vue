<script setup lang="ts">
// The helpers a task sent, one row each (5.27):
// what each was sent for, what it is doing now, and its report on request.
import { computed, onUnmounted, reactive, ref, watch } from "vue";
import { api, errorText } from "../api";
import { STATUS, tokens, wasStopped } from "../format";
import { t } from "../i18n";
import type { HelperRun, Item } from "../types";
import AppIcon from "./AppIcon.vue";
import MarkdownContent from "./MarkdownContent.vue";

const props = defineProps<{ item: Item }>();
const helpers = computed(() => props.item.helpers || []);
const running = computed(() => helpers.value.filter((h) => h.status === "running").length);
const failed = computed(() => helpers.value.filter((h) => h.status !== "running" && h.status !== "completed").length);
const used = computed(() => helpers.value.reduce((sum, h) => sum + h.tokens, 0));
const headline = computed(() => {
  const all = helpers.value.length;
  if (!running.value && wasStopped(props.item.error)) return t(`${all} helpers sent · stopped`, `派出 ${all} 个助手 · 已停止`);
  if (running.value) return t(`${all} helpers sent · ${running.value} still working`, `派出 ${all} 个助手 · ${running.value} 个还在做`);
  if (failed.value) return t(`${all} helpers sent · ${failed.value} did not finish`, `派出 ${all} 个助手 · ${failed.value} 个没做完`);
  return t(`${all} helpers reported back`, `${all} 个助手都交回了结果`);
});

const open = ref("");
const reports = reactive<Record<string, string>>({});
async function toggle(h: HelperRun) {
  open.value = open.value === h.task_id ? "" : h.task_id;
  if (!open.value || reports[h.task_id] || h.status !== "completed") return;
  try {
    reports[h.task_id] = (await api<{ answer?: string }>(`/tasks/${h.task_id}`)).answer || t("It reported nothing.", "它没有写报告。");
  } catch (error) {
    reports[h.task_id] = t(`Cannot open the report: ${errorText(error)}`, `打不开报告：${errorText(error)}`);
  }
}

// The clock only ticks while someone is working.
const now = ref(Date.now() / 1000);
let timer = 0;
watch(running, (count) => {
  window.clearInterval(timer);
  if (count) timer = window.setInterval(() => { now.value = Date.now() / 1000; }, 1000);
}, { immediate: true });
onUnmounted(() => window.clearInterval(timer));
const seconds = (h: HelperRun) => Math.round(h.status === "running" && h.began ? Math.max(0, now.value - h.began) : h.seconds);
const doing = (h: HelperRun) => (h.status === "running" ? h.step || t("Starting…", "刚出发…")
  : h.status === "completed" ? t(`Done in ${h.steps} steps`, `做完了，共 ${h.steps} 步`) : h.error || STATUS[h.status] || h.status);
</script>

<template>
  <section class="lanes" :aria-label="t('Helpers', '助手')">
    <header><AppIcon name="team" :size="16" /><b>{{ headline }}</b><span>{{ t(`${tokens(used)} tokens`, `${tokens(used)} Token`) }}</span></header>
    <ol>
      <li v-for="h in helpers" :key="h.task_id" :class="wasStopped(h.error) ? 'halted' : h.status">
        <button type="button" class="lane" :aria-expanded="open === h.task_id" @click="toggle(h)">
          <span class="state"><span v-if="h.status === 'running'" class="spinner"></span>
            <AppIcon v-else :name="h.status === 'completed' ? 'check' : wasStopped(h.error) ? 'minus' : 'alert'" :size="15" /></span>
          <span class="lane-text"><b>{{ h.title }}</b><small>{{ doing(h) }}</small></span>
          <span class="lane-numbers">{{ tokens(h.tokens) }} · {{ t(`${seconds(h)} s`, `${seconds(h)} 秒`) }}</span>
          <AppIcon name="chevron" :size="13" class="chev" />
        </button>
        <div v-if="open === h.task_id" class="lane-more">
          <p class="lane-task"><b>{{ t("Sent to do", "派它做的事") }}</b>{{ h.task }}</p>
          <div v-if="reports[h.task_id]" class="answer"><MarkdownContent :text="reports[h.task_id]" bare /></div>
        </div>
      </li>
    </ol>
  </section>
</template>
