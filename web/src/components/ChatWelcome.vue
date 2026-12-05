<script setup lang="ts">
// The empty conversation: a greeting that names the workspace.
import { computed } from "vue";
import { folderName } from "../format";
import { t } from "../i18n";
import { app } from "../stores/app";
import AppIcon from "./AppIcon.vue";

const line = computed(() => {
  if (app.workspace === "") return t("Without a workspace, start your next task.", "不使用工作区时，开始你的下一个任务。");
  const name = folderName(app.workspace ?? app.info?.workspaces?.[0]);
  return t(`In ${name}, start your next task.`, `在 ${name} 中，开始你的下一个任务。`);
});
</script>

<template>
  <div class="welcome">
    <div class="spark"><AppIcon name="spark" :size="26" /></div>
    <h1>{{ t("What do you want to get done today?", "今天，想完成什么？") }}</h1>
    <p>{{ line }}</p>
  </div>
</template>
