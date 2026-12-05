<script setup lang="ts">
// The line under the message box: workspace, what the question may do to files, work
// mode, memory and skills. Choices are remembered in this browser.
import { computed } from "vue";
import { folderName, stored } from "../format";
import { t } from "../i18n";
import { app, remember, remembered } from "../stores/app";
import type { ConversationDetail } from "../types";
import AppIcon from "./AppIcon.vue";

const props = defineProps<{ conversation: ConversationDetail | null }>();
const modes = computed((): [string, string, string][] => [
  ["general", t("General", "普通"), t("Picks skills by the question", "按问题自动挑技能")],
  ["work", t("Edit files", "改文件"),
    t("Reads the relevant files before proposing changes, with software engineering skills", "先读相关文件再提议修改，带上软件工程技能")],
  ["research", t("Research", "查证"),
    t("Cross-checks sources, separates facts from inference, cites them, with research skills", "多方核对、分清事实和推断、注明出处，带上研究技能")],
  ["docs", t("Write docs", "写文档"),
    t("Reads the material, then writes structured docs for the audience, with content skills", "先读材料，再按受众写结构化文档，带上内容技能")],
]);
const autonomies = computed((): [string, string, string][] => [
  ["propose", t("Changes need approval", "修改需批准"),
    t("The agent may propose file changes; each one is written only after you approve", "Agent 可以提议改文件；每一处都要你批准才写入")],
  ["execute_safe", t("New docs automatic", "新文档自动"),
    t("New plain docs such as .md/.txt are written directly; code, config, hidden folders and overwrites still need your approval",
      "新建 .md/.txt 等普通文档直接写入；代码、配置、隐藏目录和覆盖已有文件仍要你批准")],
  ["observe", t("Read only", "只读"),
    t("Can only list, read, count and search files; cannot propose changes", "只能列出、读取、统计、搜索文件，不能提议修改")],
]);

const roots = computed(() => app.info?.workspaces || []);
if (app.workspace === null) {
  const saved = stored("local", "taw-workspace");
  app.workspace = saved !== null && (saved === "" || roots.value.includes(saved)) ? saved : roots.value[0] || "";
}
if (!app.autonomy) {
  const saved = stored("local", "taw-autonomy");
  app.autonomy = autonomies.value.some(([v]) => v === saved) ? saved : "propose";
}
const memory = computed({ get: () => remembered("memory"), set: (on) => remember("memory", on) });
const skills = computed({ get: () => remembered("skills"), set: (on) => remember("skills", on) });
const hasWorkspace = computed(() => (props.conversation ? Boolean(props.conversation.workspace) : true));
const describe = (list: [string, string, string][], value: string | null) => list.find(([v]) => v === value)?.[2] || "";
const mcp = computed(() => (app.info?.mcp_tools
  ? t(`MCP ${app.info.mcp_tools} tools`, `MCP ${app.info.mcp_tools} 个工具`) : t("No MCP", "未配置 MCP")));

function pickWorkspace(value: string) {
  app.workspace = value;
  stored("local", "taw-workspace", value);
}
function pickAutonomy(value: string) {
  app.autonomy = value;
  stored("local", "taw-autonomy", value);
}
</script>

<template>
  <div class="composer-foot">
    <label>
      <AppIcon name="folder" :size="14" />
      <span v-if="conversation" class="fixed" :title="conversation.workspace || t('This conversation uses no workspace', '这个对话不使用工作区')">
        {{ folderName(conversation.workspace) }}</span>
      <select v-else :aria-label="t('Workspace', '工作区')" :value="app.workspace" :title="app.workspace || t('No workspace', '不使用工作区')"
              @change="pickWorkspace(($event.target as HTMLSelectElement).value)">
        <option v-for="root in roots" :key="root" :value="root">{{ folderName(root) }}</option>
        <option value="">{{ t("No workspace", "不使用工作区") }}</option>
      </select>
    </label>
    <label v-if="hasWorkspace" class="autonomy">
      <AppIcon name="shield" :size="12" />
      <select :aria-label="t('File permissions', '文件权限')" :value="app.autonomy" :title="describe(autonomies, app.autonomy)"
              @change="pickAutonomy(($event.target as HTMLSelectElement).value)">
        <option v-for="[value, text] in autonomies" :key="value" :value="value">{{ text }}</option>
      </select>
    </label>
    <span v-else class="badge green">{{ t("Read-only tools", "只读工具") }}</span>
    <select v-model="app.mode" :aria-label="t('Work mode', '工作模式')" :title="describe(modes, app.mode)">
      <option v-for="[value, text] in modes" :key="value" :value="value">{{ text }}</option>
    </select>
    <label class="memory-toggle"
           :title="t('Bring the notes you approved, and let the agent propose new ones (they take effect only with your OK)', '带上你批准过的记忆，并允许 Agent 提议记住新内容（要你同意才生效）')">
      <input v-model="memory" type="checkbox">{{ t("Memory", "记忆") }}</label>
    <label class="memory-toggle"
           :title="t('Bring the best-fitting skills for the question (up to 3), and let the agent propose new ones (they take effect only with your OK)', '按问题带上最合适的技能（最多 3 个），并允许 Agent 提议新技能（要你同意才生效）')">
      <input v-model="skills" type="checkbox">{{ t("Skills", "技能") }}</label>
    <span class="right"><AppIcon name="plug" :size="12" />{{ mcp }} · {{ t("Search", "检索") }} {{ app.info?.search || "" }}</span>
  </div>
</template>
