<script setup lang="ts">
// Under the message box: the workspace, the two switches that rarely change, and usage.
import { computed } from "vue";
import { folderName, stored } from "../format";
import { t } from "../i18n";
import { app, remember, remembered } from "../stores/app";
import type { ConversationDetail } from "../types";
import AppIcon from "./AppIcon.vue";
import ContextMeter from "./ContextMeter.vue";
import MenuPicker, { type Choice } from "./MenuPicker.vue";

const props = defineProps<{ conversation: ConversationDetail | null }>();
const roots = computed(() => app.info?.workspaces || []);
if (app.workspace === null) {
  const saved = stored("local", "taw-workspace");
  app.workspace = saved !== null && (saved === "" || roots.value.includes(saved)) ? saved : roots.value[0] || "";
}
const places = computed((): Choice[] => [
  ...roots.value.map((root) => ({ value: root, label: folderName(root), note: root })),
  { value: "", label: t("No workspace", "不使用工作区"), note: t("Just talk; no files are read", "只聊天，不读文件") },
]);
// The newest question that has called a model: a follow-up shows the last one until its own is in.
const usage = computed(() => [...(props.conversation?.items || [])].reverse().find((item) => item.usage)?.usage);
const memory = computed({ get: () => remembered("memory"), set: (on) => remember("memory", on) });
const skills = computed({ get: () => remembered("skills"), set: (on) => remember("skills", on) });

function pickWorkspace(value: string) {
  app.workspace = value;
  stored("local", "taw-workspace", value);
}
</script>

<template>
  <div class="composer-foot">
    <span v-if="props.conversation" class="place" :title="props.conversation.workspace || t('This conversation uses no workspace', '这个对话不使用工作区')">
      <AppIcon name="folder" :size="14" />{{ folderName(props.conversation.workspace) }}</span>
    <MenuPicker v-else :label="t('Workspace', '工作区')" icon="folder" :choices="places" :model-value="app.workspace"
                @update:model-value="pickWorkspace" />
    <label class="toggle small"
           :title="t('Bring the notes you approved, and let the agent propose new ones (they take effect only with your OK)', '带上你批准过的记忆，并允许 Agent 提议记住新内容（要你同意才生效）')">
      <input v-model="memory" type="checkbox"><span class="knob"></span>{{ t("Memory", "记忆") }}</label>
    <label class="toggle small"
           :title="t('Bring the best-fitting skills for the question (up to 3), and let the agent propose new ones (they take effect only with your OK)', '按问题带上最合适的技能（最多 3 个），并允许 Agent 提议新技能（要你同意才生效）')">
      <input v-model="skills" type="checkbox"><span class="knob"></span>{{ t("Skills", "技能") }}</label>
    <ContextMeter v-if="usage" :usage="usage" />
    <span v-else class="keys">{{ t("Enter to send · Shift+Enter for a new line", "Enter 发送 · Shift+Enter 换行") }}</span>
  </div>
</template>
