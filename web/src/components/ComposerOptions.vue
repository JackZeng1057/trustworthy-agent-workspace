<script setup lang="ts">
// The line under the message box: workspace, what the question may do to files, work
// mode, memory and skills. Choices are remembered in this browser.
import { computed } from "vue";
import { folderName, stored } from "../format";
import { app, remember, remembered } from "../stores/app";
import type { ConversationDetail } from "../types";
import AppIcon from "./AppIcon.vue";

const props = defineProps<{ conversation: ConversationDetail | null }>();
const MODES: [string, string, string][] = [
  ["general", "普通", "按问题自动挑技能"],
  ["work", "改文件", "先读相关文件再提议修改，带上软件工程技能"],
  ["research", "查证", "多方核对、分清事实和推断、注明出处，带上研究技能"],
  ["docs", "写文档", "先读材料，再按受众写结构化文档，带上内容技能"],
];
const AUTONOMY: [string, string, string][] = [
  ["propose", "修改需批准", "Agent 可以提议改文件；每一处都要你批准才写入"],
  ["execute_safe", "新文档自动", "新建 .md/.txt 等普通文档直接写入；代码、配置、隐藏目录和覆盖已有文件仍要你批准"],
  ["observe", "只读", "只能列出、读取、统计、搜索文件，不能提议修改"],
];

const roots = computed(() => app.info?.workspaces || []);
if (app.workspace === null) {
  const saved = stored("local", "taw-workspace");
  app.workspace = saved !== null && (saved === "" || roots.value.includes(saved)) ? saved : roots.value[0] || "";
}
if (!app.autonomy) {
  const saved = stored("local", "taw-autonomy");
  app.autonomy = AUTONOMY.some(([v]) => v === saved) ? saved : "propose";
}
const memory = computed({ get: () => remembered("memory"), set: (on) => remember("memory", on) });
const skills = computed({ get: () => remembered("skills"), set: (on) => remember("skills", on) });
const hasWorkspace = computed(() => (props.conversation ? Boolean(props.conversation.workspace) : true));
const describe = (list: [string, string, string][], value: string | null) => list.find(([v]) => v === value)?.[2] || "";
const mcp = computed(() => (app.info?.mcp_tools ? `MCP ${app.info.mcp_tools} 个工具` : "未配置 MCP"));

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
      <span v-if="conversation" class="fixed" :title="conversation.workspace || '这个对话不使用工作区'">
        {{ folderName(conversation.workspace) }}</span>
      <select v-else aria-label="工作区" :value="app.workspace" :title="app.workspace || '不使用工作区'"
              @change="pickWorkspace(($event.target as HTMLSelectElement).value)">
        <option v-for="root in roots" :key="root" :value="root">{{ folderName(root) }}</option>
        <option value="">不使用工作区</option>
      </select>
    </label>
    <label v-if="hasWorkspace" class="autonomy">
      <AppIcon name="shield" :size="12" />
      <select aria-label="文件权限" :value="app.autonomy" :title="describe(AUTONOMY, app.autonomy)"
              @change="pickAutonomy(($event.target as HTMLSelectElement).value)">
        <option v-for="[value, text] in AUTONOMY" :key="value" :value="value">{{ text }}</option>
      </select>
    </label>
    <span v-else class="badge green">只读工具</span>
    <select v-model="app.mode" aria-label="工作模式" :title="describe(MODES, app.mode)">
      <option v-for="[value, text] in MODES" :key="value" :value="value">{{ text }}</option>
    </select>
    <label class="memory-toggle" title="带上你批准过的记忆，并允许 Agent 提议记住新内容（要你同意才生效）">
      <input v-model="memory" type="checkbox">记忆</label>
    <label class="memory-toggle" title="按问题带上最合适的技能（最多 3 个），并允许 Agent 提议新技能（要你同意才生效）">
      <input v-model="skills" type="checkbox">技能</label>
    <span class="right"><AppIcon name="plug" :size="12" />{{ mcp }} · 检索 {{ app.info?.search || "" }}</span>
  </div>
</template>
