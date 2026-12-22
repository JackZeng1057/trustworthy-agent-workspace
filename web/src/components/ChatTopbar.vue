<script setup lang="ts">
// Top bar: sidebar toggle, where you are, what is going on, run details.
import { computed } from "vue";
import { link } from "../api";
import { folderName } from "../format";
import { t } from "../i18n";
import { app, toggleSidebar } from "../stores/app";
import { runningItem } from "../stores/chat";
import AppIcon from "./AppIcon.vue";

defineProps<{ showToggle: boolean }>();
const chat = computed(() => app.route.page === "chat");
const title = computed(() => app.current?.title || t("New task", "新任务")); // a page shows its own
const lastTask = computed(() => app.current?.items.at(-1)?.task_id);
const state = computed((): [string, string] => (!link.online ? ["bad", t("Cannot reach the service", "连不上服务")]
  : app.waiting ? ["awaiting_approval", t("Waiting for your approval", "等你批准")]
  : app.busy ? ["running", runningItem()?.stopping ? t("Stopping…", "正在停…") : t("Running", "正在运行")] : ["ok", t("Ready", "准备就绪")]));

function inspect() {
  app.inspecting = app.inspecting ? null : lastTask.value || null;
}
</script>

<template>
  <header class="topbar">
    <button v-show="showToggle" type="button" class="icon-btn" :title="t('Expand sidebar', '展开侧边栏')" :aria-label="t('Expand sidebar', '展开侧边栏')"
            @click="toggleSidebar"><AppIcon name="sidebar" /></button>
    <div class="crumbs">
      <span v-if="chat" class="title" :title="title">{{ title }}</span>
      <span v-if="app.current" class="place" :title="app.current.workspace || undefined">{{ folderName(app.current.workspace) }}</span>
    </div>
    <span class="conn" role="status"><span :class="`dot ${state[0]}`"></span>{{ state[1] }}</span>
    <button v-if="chat" type="button" class="icon-btn" :class="{ on: app.inspecting }" :disabled="!lastTask" :title="t('Run details', '运行详情')"
            :aria-label="t('Run details', '运行详情')" @click="inspect"><AppIcon name="panel" /></button>
  </header>
</template>
