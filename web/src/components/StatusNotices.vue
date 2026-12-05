<script setup lang="ts">
// Bottom status bar: where questions run, and whether something is running or waiting.
import { computed } from "vue";
import { link } from "../api";
import { folderName } from "../format";
import { t } from "../i18n";
import { app } from "../stores/app";
import AppIcon from "./AppIcon.vue";

const workspace = computed(() => app.current?.workspace ?? app.workspace);
const label = computed(() => (!link.online ? t("Cannot reach the service", "连不上服务")
  : app.waiting ? t("Waiting for your approval", "等你批准")
  : app.busy ? t("Running", "正在运行") : t("Ready", "准备就绪")));
const tone = computed(() => (!link.online ? "bad" : app.busy ? "running" : "ok"));
</script>

<template>
  <footer class="statusbar">
    <span><AppIcon name="monitor" :size="12" />{{ t("Local workspace", "本地工作空间") }} · {{ folderName(workspace) }}</span>
    <span>{{ label }}<span :class="`dot ${tone}`"></span></span>
  </footer>
</template>
