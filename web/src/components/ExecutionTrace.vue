<script setup lang="ts">
// The "执行过程" card above an answer: one line per step, open while the task runs.
import { computed, ref, watch } from "vue";
import { clock } from "../format";
import type { Item } from "../types";
import AppIcon from "./AppIcon.vue";

const HEADLINE: Record<string, string> = {
  completed: "已完成操作 · 查看过程",
  failed: "执行失败 · 查看过程",
  budget_exceeded: "超出预算 · 查看过程",
  interrupted: "已中断 · 查看过程",
  awaiting_approval: "等你批准 · 查看过程",
};
const KIND_ICON: Record<string, string> = {
  failed: "alert", compacted: "fold", tool: "tools", switched: "refresh", retrying: "history" };

const props = defineProps<{ item: Item }>();
const open = ref(props.item.status === "running");
// Open while the task runs; folded once it stops, as the old page did.
watch(() => props.item.status, (status) => { open.value = status === "running"; });
const running = computed(() => props.item.status === "running");
const headline = computed(() => {
  const latest = props.item.steps.filter((s) => s.kind !== "phase").at(-1);
  if (running.value) return `正在处理${latest ? `：${latest.text}` : "…"}`;
  return HEADLINE[props.item.status] || "查看过程";
});
</script>

<template>
  <section class="trace" :class="{ open }">
    <button type="button" class="trace-head" aria-label="展开或收起执行过程" @click="open = !open">
      <span :class="running ? 'spinner' : `dot ${item.status}`"></span>
      <span>{{ headline }}</span>
      <span class="count">{{ item.steps.length }} 个步骤</span>
      <AppIcon name="chevron" :size="14" class="chev" />
    </button>
    <ol>
      <li v-for="(s, i) in item.steps" :key="i" :class="s.kind">
        <AppIcon :name="KIND_ICON[s.kind] || 'code'" :size="13" />
        <span class="text">{{ s.text }}</span>
        <time>{{ clock(s.at) }}</time>
      </li>
    </ol>
  </section>
</template>
