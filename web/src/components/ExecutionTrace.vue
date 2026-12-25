<script setup lang="ts">
// The "steps" (执行过程) card above an answer: one line per step, open while the task runs.
import { computed, ref, watch } from "vue";
import { clock, statusDot, wasStopped } from "../format";
import { t } from "../i18n";
import type { Item } from "../types";
import type { IconName } from "../icons";
import AppIcon from "./AppIcon.vue";

const headlines = (): Record<string, string> => ({
  completed: t("Done · see the steps", "已完成操作 · 查看过程"),
  failed: t("Failed · see the steps", "执行失败 · 查看过程"),
  budget_exceeded: t("Over budget · see the steps", "超出预算 · 查看过程"),
  interrupted: t("Interrupted · see the steps", "已中断 · 查看过程"),
  awaiting_approval: t("Waiting for your approval · see the steps", "等你批准 · 查看过程"),
});
const KIND_ICON: Record<string, IconName> = {
  failed: "alert", compacted: "fold", tool: "tools", switched: "refresh", retrying: "retry", helpers: "team",
  memory: "memory" };

const props = defineProps<{ item: Item }>();
const open = ref(props.item.status === "running");
// Open while the task runs; folded once it stops, as the old page did.
watch(() => props.item.status, (status) => { open.value = status === "running"; });
const running = computed(() => props.item.status === "running");
const headline = computed(() => {
  const steps = props.item.steps;
  const last = steps.at(-1);
  const seen = steps.filter((s) => s.kind !== "phase").at(-1);
  // "Network lost, retrying" is over once anything follows it (the task was continued).
  const latest = seen?.kind === "retrying" ? last : seen;
  if (running.value) return latest ? t(`Working: ${latest.text}`, `正在处理：${latest.text}`) : t("Working…", "正在处理…");
  if (wasStopped(props.item.error)) return t("Stopped · see the steps", "已停止 · 查看过程");
  return headlines()[props.item.status] || t("See the steps", "查看过程");
});
</script>

<template>
  <section class="trace" :class="{ open }">
    <button type="button" class="trace-head" :aria-label="t('Show or hide the steps', '展开或收起执行过程')" @click="open = !open">
      <span :class="running ? 'spinner' : statusDot(item.status, item.error)"></span>
      <span>{{ headline }}</span>
      <span class="count">{{ t(`${item.steps.length} steps`, `${item.steps.length} 个步骤`) }}</span>
      <AppIcon name="chevron" :size="14" class="chev" />
    </button>
    <ol>
      <li v-for="(s, i) in item.steps" :key="i" :class="s.kind">
        <AppIcon :name="KIND_ICON[s.kind] || 'step'" :size="13" />
        <span class="text">{{ s.text }}</span>
        <time>{{ clock(s.at) }}</time>
      </li>
    </ol>
  </section>
</template>
