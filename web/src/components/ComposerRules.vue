<script setup lang="ts">
// In the message box's bar: what the question may do to files, and the way of working.
import { computed } from "vue";
import { stored } from "../format";
import { t } from "../i18n";
import { app } from "../stores/app";
import type { ConversationDetail } from "../types";
import MenuPicker, { type Choice } from "./MenuPicker.vue";

const props = defineProps<{ conversation: ConversationDetail | null }>();
const modes = computed((): Choice[] => [
  { value: "general", label: t("General", "普通"), note: t("Picks skills by the question", "按问题自动挑技能") },
  { value: "work", label: t("Edit files", "改文件"),
    note: t("Reads the relevant files before proposing changes, with software engineering skills", "先读相关文件再提议修改，带上软件工程技能") },
  { value: "research", label: t("Research", "查证"),
    note: t("Cross-checks sources, separates facts from inference, cites them, with research skills", "多方核对、分清事实和推断、注明出处，带上研究技能") },
  { value: "docs", label: t("Write docs", "写文档"),
    note: t("Reads the material, then writes structured docs for the audience, with content skills", "先读材料，再按受众写结构化文档，带上内容技能") },
]);
const autonomies = computed((): Choice[] => [
  { value: "propose", label: t("Changes need approval", "修改需批准"),
    note: t("The agent may propose file changes; each one is written only after you approve", "Agent 可以提议改文件；每一处都要你批准才写入") },
  { value: "execute_safe", label: t("New docs automatic", "新文档自动"),
    note: t("New plain docs such as .md/.txt are written directly; code, config, hidden folders and overwrites still need your approval",
      "新建 .md/.txt 等普通文档直接写入；代码、配置、隐藏目录和覆盖已有文件仍要你批准") },
  { value: "observe", label: t("Read only", "只读"),
    note: t("Can only list, read, count and search files; cannot propose changes", "只能列出、读取、统计、搜索文件，不能提议修改") },
]);
if (!app.autonomy) {
  const saved = stored("local", "taw-autonomy");
  app.autonomy = autonomies.value.some((c) => c.value === saved) ? saved : "propose";
}
const hasWorkspace = computed(() => Boolean(props.conversation ? props.conversation.workspace : app.workspace));

function pickAutonomy(value: string) {
  app.autonomy = value;
  stored("local", "taw-autonomy", value);
}
</script>

<template>
  <MenuPicker v-if="hasWorkspace" :label="t('File permissions', '文件权限')" icon="shield" :choices="autonomies"
              :model-value="app.autonomy" @update:model-value="pickAutonomy" />
  <MenuPicker class="brief" :label="t('Work mode', '工作模式')" icon="sliders" :choices="modes" :model-value="app.mode"
              @update:model-value="app.mode = $event" />
</template>
