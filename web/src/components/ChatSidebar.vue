<script setup lang="ts">
// Left sidebar: new task, search, navigation, conversations, settings, version.
import { app, go, newTask, toggleSidebar } from "../stores/app";
import type { Page } from "../types";
import AppIcon from "./AppIcon.vue";
import ConversationList from "./ConversationList.vue";

const NAV: [Page, string, string][] = [["chat", "chat", "对话"], ["tools", "tools", "工具与诊断"],
  ["files", "folder", "项目文件"], ["actions", "file", "文件操作"], ["memory", "history", "记忆"], ["skills", "spark", "技能"]];
const SETTINGS: [Page, string, string][] = [["mcp", "plug", "MCP 服务"], ["safety", "shield", "能力与安全"],
  ["provider", "settings", "Provider 配置"]];
const active = (page: Page) => app.route.page === page && !(page === "chat" && app.route.id);

function open(page: Page) {
  app.sideOpen = false;
  go(page);
}
</script>

<template>
  <aside class="sidebar" aria-label="导航">
    <div class="brand">
      <div class="brand-mark"><AppIcon name="chat" :size="15" /></div>
      <div><div class="brand-name">TAW</div><div class="brand-sub">Workspace</div></div>
      <button type="button" class="icon-btn" title="收起侧边栏" aria-label="收起侧边栏" @click="toggleSidebar">
        <AppIcon name="sidebar" /></button>
    </div>
    <div class="side-group">
      <button type="button" class="nav-item primary-nav" @click="newTask">
        <AppIcon name="compose" /><span class="label">新任务</span></button>
      <button type="button" class="nav-item" @click="app.searchOpen = true">
        <AppIcon name="search" /><span class="label">搜索任务</span><span class="kbd">⌘ K</span></button>
    </div>
    <div v-for="group in [NAV]" :key="'nav'" class="side-group">
      <button v-for="[page, icon, label] in group" :key="page" type="button" class="nav-item"
              :class="{ active: active(page) }" @click="open(page)">
        <AppIcon :name="icon" /><span class="label">{{ label }}</span></button>
    </div>
    <ConversationList />
    <div class="side-group">
      <button v-for="[page, icon, label] in SETTINGS" :key="page" type="button" class="nav-item"
              :class="{ active: active(page) }" @click="open(page)">
        <AppIcon :name="icon" /><span class="label">{{ label }}</span></button>
    </div>
    <div class="side-foot">
      <div class="avatar"><AppIcon name="monitor" /></div>
      <div><div>本地工作空间</div><small>TAW {{ app.info?.version || "" }}</small></div>
    </div>
  </aside>
</template>
