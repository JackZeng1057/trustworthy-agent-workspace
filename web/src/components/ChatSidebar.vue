<script setup lang="ts">
// Left sidebar: new task, search, navigation, conversations, settings, version.
import { t } from "../i18n";
import { app, go, newTask, PAGES, toggleSidebar } from "../stores/app";
import type { Page } from "../types";
import AppIcon from "./AppIcon.vue";
import ConversationList from "./ConversationList.vue";
import LanguageSwitch from "./LanguageSwitch.vue";

// Labels come from PAGES, so they follow the page's language.
const NAV: [Page, string][] = [["chat", "chat"], ["tools", "tools"], ["files", "folder"], ["actions", "file"],
  ["memory", "history"], ["skills", "spark"]];
const SETTINGS: [Page, string][] = [["mcp", "plug"], ["safety", "shield"], ["provider", "settings"]];
const active = (page: Page) => app.route.page === page && !(page === "chat" && app.route.id);

function open(page: Page) {
  app.sideOpen = false;
  go(page);
}
</script>

<template>
  <aside class="sidebar" :aria-label="t('Navigation', '导航')">
    <div class="brand">
      <div class="brand-mark"><AppIcon name="chat" :size="15" /></div>
      <div><div class="brand-name">TAW</div><div class="brand-sub">Workspace</div></div>
      <button type="button" class="icon-btn" :title="t('Collapse sidebar', '收起侧边栏')" :aria-label="t('Collapse sidebar', '收起侧边栏')" @click="toggleSidebar">
        <AppIcon name="sidebar" /></button>
    </div>
    <div class="side-group">
      <button type="button" class="nav-item primary-nav" @click="newTask">
        <AppIcon name="compose" /><span class="label">{{ t("New task", "新任务") }}</span></button>
      <button type="button" class="nav-item" @click="app.searchOpen = true">
        <AppIcon name="search" /><span class="label">{{ t("Search tasks", "搜索任务") }}</span><span class="kbd">⌘ K</span></button>
    </div>
    <div v-for="group in [NAV]" :key="'nav'" class="side-group">
      <button v-for="[page, icon] in group" :key="page" type="button" class="nav-item"
              :class="{ active: active(page) }" @click="open(page)">
        <AppIcon :name="icon" /><span class="label">{{ PAGES[page] }}</span></button>
    </div>
    <ConversationList />
    <div class="side-group">
      <button v-for="[page, icon] in SETTINGS" :key="page" type="button" class="nav-item"
              :class="{ active: active(page) }" @click="open(page)">
        <AppIcon :name="icon" /><span class="label">{{ PAGES[page] }}</span></button>
    </div>
    <div class="side-foot">
      <div class="avatar"><AppIcon name="monitor" /></div>
      <div class="foot-text"><div>{{ t("Local workspace", "本地工作空间") }}</div><small>TAW {{ app.info?.version || "" }}</small></div>
      <LanguageSwitch />
    </div>
  </aside>
</template>
