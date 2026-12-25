<script setup lang="ts">
// Top bar: sidebar toggle, the conversation, what is going on, run details. Pages have their own
// title, so there it shows only when the sidebar is away or something needs saying.
import { computed } from "vue";
import { link } from "../api";
import { folderName } from "../format";
import { t } from "../i18n";
import { app, toggleSidebar } from "../stores/app";
import { runningItem } from "../stores/chat";
import AppIcon from "./AppIcon.vue";

const props = defineProps<{ showToggle: boolean }>();
const chat = computed(() => app.route.page === "chat");
const title = computed(() => app.current?.title || t("New task", "新任务")); // a page shows its own
const lastTask = computed(() => app.current?.items.at(-1)?.task_id);
const state = computed((): [string, string] => (!link.online ? ["bad", t("Cannot reach the service", "连不上服务")]
  : app.waiting ? ["awaiting_approval", t("Waiting for your approval", "等你批准")]
  : app.busy ? ["running", runningItem()?.stopping ? t("Stopping…", "正在停…") : t("Running", "正在运行")] : ["ok", ""]));
const shown = computed(() => chat.value || props.showToggle || state.value[0] !== "ok");

function inspect() {
  app.inspecting = app.inspecting ? null : lastTask.value || null;
}
</script>

<template>
  <header v-if="shown" class="topbar">
    <button v-show="showToggle" type="button" class="icon-btn" :title="t('Expand sidebar', '展开侧边栏')" :aria-label="t('Expand sidebar', '展开侧边栏')"
            @click="toggleSidebar"><AppIcon name="sidebar" /></button>
    <div class="crumbs">
      <span v-if="chat" class="title" :title="title">{{ title }}</span>
      <span v-if="app.current" class="place" :title="app.current.workspace || undefined">{{ folderName(app.current.workspace) }}</span>
    </div>
    <span class="conn" role="status"><template v-if="state[1]"><span :class="`dot ${state[0]}`"></span>{{ state[1] }}</template></span>
    <button v-if="chat && lastTask" type="button" class="icon-btn" :class="{ on: app.inspecting }" :title="t('Run details', '运行详情')"
            :aria-label="t('Run details', '运行详情')" @click="inspect"><AppIcon name="panel" /></button>
  </header>
</template>
