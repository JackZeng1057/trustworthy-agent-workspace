<script setup lang="ts">
// ⌘K: find a conversation by title.
import { computed, nextTick, ref, watch } from "vue";
import { statusDot } from "../format";
import { app, go } from "../stores/app";
import { t } from "../i18n";

const query = ref("");
const input = ref<HTMLInputElement | null>(null);
const found = computed(() => {
  const needle = query.value.trim().toLowerCase();
  return app.conversations.filter((c) => c.title.toLowerCase().includes(needle)).slice(0, 20);
});
watch(() => app.searchOpen, (open) => { if (open) { query.value = ""; nextTick(() => input.value?.focus()); } });

function pick(id: string) {
  app.searchOpen = false;
  go("chat", id);
}
function first(event: KeyboardEvent) {
  if (!event.isComposing && found.value.length) pick(found.value[0].id);
}
</script>

<template>
  <div v-if="app.searchOpen" class="overlay" @click.self="app.searchOpen = false">
    <div class="search-box" role="dialog" :aria-label="t('Search tasks', '搜索任务')">
      <input ref="input" v-model="query" type="search" :placeholder="t('Search task titles', '搜索任务标题')" autocomplete="off"
             @keydown.enter="first">
      <ul>
        <li v-for="c in found" :key="c.id">
          <button type="button" @click="pick(c.id)"><span :class="statusDot(c.status, c.error)"></span><span>{{ c.title }}</span></button>
        </li>
        <li v-if="!found.length" class="empty-hint">{{ query.trim() ? t("No matching tasks", "没有匹配的任务") : t("No tasks yet", "还没有任务") }}</li>
      </ul>
    </div>
  </div>
</template>
