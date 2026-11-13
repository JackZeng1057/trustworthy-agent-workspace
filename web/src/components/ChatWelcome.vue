<script setup lang="ts">
// The empty conversation: a greeting that names the workspace.
import { computed } from "vue";
import { folderName } from "../format";
import { app } from "../stores/app";
import AppIcon from "./AppIcon.vue";

const where = computed(() => app.workspace === ""
  ? "不使用工作区时" : `在 ${folderName(app.workspace ?? app.info?.workspaces?.[0])} 中`);
</script>

<template>
  <div class="welcome">
    <div class="spark"><AppIcon name="spark" :size="26" /></div>
    <h1>今天，想完成什么？</h1>
    <p>{{ where }}，开始你的下一个任务。</p>
  </div>
</template>
