<script setup lang="ts">
// Top bar: sidebar toggle, where you are, connection, run details.
import { computed } from "vue";
import { link } from "../api";
import { folderName } from "../format";
import { t } from "../i18n";
import { app, PAGES, toggleSidebar } from "../stores/app";
import AppIcon from "./AppIcon.vue";

defineProps<{ showToggle: boolean }>();
const chat = computed(() => app.route.page === "chat");
const workspace = computed(() => (app.current ? app.current.workspace : app.workspace ?? app.info?.workspaces?.[0]));
const title = computed(() => (chat.value ? app.current?.title || t("New task", "新任务") : PAGES[app.route.page]));
const lastTask = computed(() => app.current?.items.at(-1)?.task_id);

function inspect() {
  app.inspecting = app.inspecting ? null : lastTask.value || null;
}
</script>

<template>
  <header class="topbar">
    <button v-show="showToggle" type="button" class="icon-btn" :title="t('Expand sidebar', '展开侧边栏')" :aria-label="t('Expand sidebar', '展开侧边栏')"
            @click="toggleSidebar"><AppIcon name="sidebar" /></button>
    <div class="crumbs">
      <AppIcon name="folder" />
      <span class="place" :title="chat && workspace ? workspace : undefined">{{ chat ? folderName(workspace) : "TAW" }}</span>
      <span class="sep">/</span>
      <span class="title" :title="title">{{ title }}</span>
    </div>
    <span class="conn"><span :class="`dot ${link.online ? 'ok' : 'bad'}`"></span>
      <span class="label">{{ link.online ? t("Connected", "已连接") : t("Offline", "连不上") }}</span></span>
    <button type="button" class="icon-btn" :class="{ on: app.inspecting }" :disabled="!lastTask" :title="t('Run details', '运行详情')"
            :aria-label="t('Run details', '运行详情')" @click="inspect"><AppIcon name="panel" /></button>
  </header>
</template>
