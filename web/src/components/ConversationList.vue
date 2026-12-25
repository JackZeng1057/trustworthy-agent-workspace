<script setup lang="ts">
// Conversations grouped by project: the newest five, the rest on request; rename or
// remove from the "more" menu.
import { computed, nextTick, ref } from "vue";
import { api } from "../api";
import { folderName, statusDot, statusText } from "../format";
import { t } from "../i18n";
import { app, go, refreshConversations } from "../stores/app";
import type { Conversation } from "../types";
import AppIcon from "./AppIcon.vue";

const SHOWN = 5;
const menu = ref<string | null>(null);
const renaming = ref<string | null>(null);
const draft = ref("");
const input = ref<HTMLInputElement[]>([]);

const groups = computed(() => {
  const found = new Map<string, Conversation[]>();
  for (const c of app.conversations) {
    const key = c.workspace || "";
    if (!found.has(key)) found.set(key, []);
    found.get(key)!.push(c);
  }
  return [...found.entries()];
});

function flip(workspace: string) {
  if (app.expanded.has(workspace)) app.expanded.delete(workspace);
  else app.expanded.add(workspace);
}

function open(c: Conversation) {
  app.sideOpen = false;
  go("chat", c.id);
}

function startRename(c: Conversation) {
  menu.value = null;
  renaming.value = c.id;
  draft.value = c.title;
  nextTick(() => { input.value[0]?.focus(); input.value[0]?.select(); });
}

async function finish(c: Conversation, save: boolean) {
  if (renaming.value !== c.id) return;
  renaming.value = null;
  const title = draft.value.trim();
  if (save && title && title !== c.title) {
    await api(`/ui/conversations/${c.id}`, { method: "PATCH", body: JSON.stringify({ title }) }).catch(() => {});
  }
  await refreshConversations();
}

async function remove(c: Conversation) {
  menu.value = null;
  const ask = t(
    `Remove “${c.title}” from the list?\nThe questions and answers stay in the local event store; they are only hidden.`,
    `把「${c.title}」从列表删除？\n问答记录仍保留在本机事件库里，只是不再显示。`,
  );
  if (!window.confirm(ask)) return;
  await api(`/ui/conversations/${c.id}`, { method: "DELETE" }).catch(() => {});
  if (app.route.id === c.id) go("chat");
  await refreshConversations();
}

document.addEventListener("click", () => { menu.value = null; });
</script>

<template>
  <div class="projects">
    <div class="projects-head">
      <span>{{ t("Projects", "项目") }}</span>
      <button type="button" class="icon-btn" :title="t('Refresh', '刷新')" :aria-label="t('Refresh', '刷新')"
              @click="refreshConversations">
        <AppIcon name="refresh" :size="14" /></button>
    </div>
    <p v-if="!app.conversations.length" class="none">{{ t("No conversations yet. Ask your first question.", "还没有对话。问第一个问题吧。") }}</p>
    <div v-for="[workspace, items] in groups" :key="workspace" class="project">
      <div class="project-name" :title="workspace || t('No workspace', '不使用工作区')">
        <AppIcon name="folder" :size="15" /><span>{{ folderName(workspace) }}</span></div>
      <div v-for="c in app.expanded.has(workspace) ? items : items.slice(0, SHOWN)" :key="c.id" class="conv"
           :class="{ active: app.route.id === c.id, 'menu-open': menu === c.id }">
        <input v-if="renaming === c.id" ref="input" v-model="draft" maxlength="200"
               @keydown.enter="!$event.isComposing && finish(c, true)" @keydown.esc="finish(c, false)"
               @blur="finish(c, true)">
        <template v-else>
          <button type="button" class="open" :title="t(`${c.title} (${statusText(c.status, c.error)} · ${c.turns} questions)`, `${c.title}（${statusText(c.status, c.error)} · ${c.turns} 问）`)"
                  @click="open(c)">{{ c.title }}</button>
          <span :class="statusDot(c.status, c.error)" :title="statusText(c.status, c.error)"></span>
          <button type="button" class="icon-btn more" :title="t('More', '更多操作')" :aria-label="t('More', '更多操作')"
                  @click.stop="menu = menu === c.id ? null : c.id"><AppIcon name="more" /></button>
          <div v-if="menu === c.id" class="menu" @click.stop>
            <button type="button" @click="startRename(c)">{{ t("Rename", "重命名") }}</button>
            <button type="button" class="danger" @click="remove(c)">{{ t("Remove from list", "从列表删除") }}</button>
          </div>
        </template>
      </div>
      <button v-if="items.length > SHOWN" type="button" class="show-more" @click="flip(workspace)">
        {{ app.expanded.has(workspace) ? t("Show less", "收起")
          : t(`Show ${items.length - SHOWN} more`, `展开显示 ${items.length - SHOWN}`) }}</button>
    </div>
  </div>
</template>
