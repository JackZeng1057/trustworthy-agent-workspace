<script setup lang="ts">
// Left sidebar: new task, search, conversations, the management pages, version.
import { computed } from "vue";
import { t } from "../i18n";
import { app, go, newTask, PAGES, toggleSidebar } from "../stores/app";
import type { IconName } from "../icons";
import type { Page } from "../types";
import AppIcon from "./AppIcon.vue";
import ConversationList from "./ConversationList.vue";
import LanguageSwitch from "./LanguageSwitch.vue";

// Short names, two to a row; the page's full name is in the tooltip and on the page.
const manage = computed((): [Page, IconName, string][] => [
  ["files", "folder", t("Files", "文件")], ["actions", "changes", t("Changes", "改动")],
  ["memory", "memory", t("Memory", "记忆")], ["skills", "skills", t("Skills", "技能")],
  ["tools", "tools", t("Tools", "工具")], ["mcp", "plug", "MCP"],
  ["safety", "shield", t("Safety", "安全")], ["provider", "model", t("Models", "模型")],
]);

function open(page: Page) {
  app.sideOpen = false;
  go(page);
}
</script>

<template>
  <aside class="sidebar" :aria-label="t('Navigation', '导航')">
    <div class="brand">
      <div class="brand-mark"><AppIcon name="brand" :size="19" /></div>
      <div class="brand-name">TAW</div>
      <button type="button" class="icon-btn" :title="t('Search tasks', '搜索任务')" :aria-label="t('Search tasks', '搜索任务')" @click="app.searchOpen = true">
        <AppIcon name="search" /></button>
      <button type="button" class="icon-btn" :title="t('Collapse sidebar', '收起侧边栏')" :aria-label="t('Collapse sidebar', '收起侧边栏')" @click="toggleSidebar">
        <AppIcon name="sidebar" /></button>
    </div>
    <button type="button" class="new-task" @click="newTask"><AppIcon name="plus" />{{ t("New task", "新任务") }}</button>
    <ConversationList />
    <nav class="manage" :aria-label="t('Manage', '管理')">
      <button v-for="[page, icon, name] in manage" :key="page" type="button" :title="PAGES[page]"
              :class="{ active: app.route.page === page }" :aria-current="app.route.page === page ? 'page' : undefined" @click="open(page)">
        <AppIcon :name="icon" /><span>{{ name }}</span></button>
    </nav>
    <div class="side-foot">
      <span>{{ t("On this computer", "本机运行") }} · {{ app.info?.version || "" }}</span>
      <LanguageSwitch />
    </div>
  </aside>
</template>
