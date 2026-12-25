<script setup lang="ts">
// Left sidebar: new task, search, files and changes, conversations, settings, language.
import { computed } from "vue";
import { t } from "../i18n";
import { app, go, isSetting, newTask, PAGES, toggleSidebar } from "../stores/app";
import type { IconName } from "../icons";
import type { Page } from "../types";
import AppIcon from "./AppIcon.vue";
import ConversationList from "./ConversationList.vue";
import LanguageSwitch from "./LanguageSwitch.vue";

const work = computed((): [Page, IconName][] => [["files", "folder"], ["actions", "changes"]]);
const searchKeys = /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘K" : "Ctrl K";

function open(page: Page) {
  app.sideOpen = false;
  go(page);
}
</script>

<template>
  <aside class="sidebar" :aria-label="t('Navigation', '导航')">
    <div class="brand">
      <div class="brand-mark"><AppIcon name="brand" :size="17" /></div>
      <div class="brand-name">TAW</div>
      <button type="button" class="icon-btn" :title="t('Collapse sidebar', '收起侧边栏')" :aria-label="t('Collapse sidebar', '收起侧边栏')" @click="toggleSidebar">
        <AppIcon name="sidebar" /></button>
    </div>
    <nav class="places" :aria-label="t('Work', '工作')">
      <button type="button" class="place-btn" :class="{ active: app.route.page === 'chat' && !app.route.id }" @click="newTask">
        <AppIcon name="compose" /><span>{{ t("New task", "新任务") }}</span></button>
      <button type="button" class="place-btn" @click="app.searchOpen = true">
        <AppIcon name="search" /><span>{{ t("Search tasks", "搜索任务") }}</span><kbd>{{ searchKeys }}</kbd></button>
      <button v-for="[page, icon] in work" :key="page" type="button" class="place-btn" :class="{ active: app.route.page === page }"
              :aria-current="app.route.page === page ? 'page' : undefined" @click="open(page)">
        <AppIcon :name="icon" /><span>{{ PAGES[page] }}</span></button>
    </nav>
    <ConversationList />
    <div class="side-foot">
      <button type="button" class="place-btn" :class="{ active: isSetting(app.route.page) }" @click="open('provider')">
        <AppIcon name="settings" /><span>{{ t("Settings", "设置") }}</span></button>
      <LanguageSwitch />
    </div>
  </aside>
</template>
