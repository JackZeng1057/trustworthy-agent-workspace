<script setup lang="ts">
// The empty conversation: a greeting that names the workspace.
import { computed } from "vue";
import { folderName } from "../format";
import { t } from "../i18n";
import { app } from "../stores/app";

const line = computed(() => {
  if (app.workspace === "") return t("No workspace is in use, so this is just a conversation.", "没有使用工作区，这次只聊天。");
  const name = folderName(app.workspace ?? app.info?.workspaces?.[0]);
  return t(`TAW reads ${name} and shows where each answer comes from. Files change only with your OK.`,
    `TAW 会读 ${name} 里的文件，回答都注明出处；要改文件，先经你同意。`);
});
</script>

<template>
  <div class="welcome">
    <svg class="lines" viewBox="0 0 220 60" aria-hidden="true">
      <path class="line-0" d="M34 30C62 30 58 10 88 10H132C162 10 158 30 186 30" />
      <path class="line-2" d="M34 30C62 30 58 50 88 50H132C162 50 158 30 186 30" />
      <path class="line-1" d="M34 30H186" />
      <path class="main" d="M4 30H34M186 30H216" />
      <circle cx="34" cy="30" r="5" /><circle cx="186" cy="30" r="5" />
    </svg>
    <h1>{{ t("What do you want to get done today?", "今天，想完成什么？") }}</h1>
    <p>{{ line }}</p>
  </div>
</template>
