<script setup lang="ts">
// Tools & diagnostics (工具与诊断): the runtime shared with the terminal, and the tool catalog.
import { computed, onMounted, ref } from "vue";
import { api, errorText } from "../api";
import { tokens } from "../format";
import { t } from "../i18n";
import { app } from "../stores/app";
import AppIcon from "./AppIcon.vue";
import InfoRows, { type Value } from "./InfoRows.vue";
import PageFrame from "./PageFrame.vue";
import PageSection from "./PageSection.vue";

interface Tool { name: string; description: string; read_only: boolean; source: string }
const tools = ref<Tool[]>([]);
const problem = ref("");
const yes = (flag: boolean, on: string, off: string): Value => ({ badge: flag ? on : off, tone: flag ? "green" : "orange" });

async function load() {
  problem.value = "";
  try {
    tools.value = await api<Tool[]>("/ui/tools");
  } catch (error) {
    problem.value = errorText(error);
  }
}
onMounted(load);
const brief = (text: string) => text.split(/(?<=[.。])\s|(?<=。)|: /)[0];

const facts = computed((): [string, Value][] => {
  const info = app.info!;
  const roots = info.workspaces.length;
  return [
    [t("Service", "服务"), yes(true, t("OK", "正常"), "")],
    [t("Model", "模型"), info.model],
    [t("Context limit", "上下文上限"), t(`${tokens(info.context_limit)} tokens`, `${tokens(info.context_limit)} Token`)],
    [t("Search", "检索"), info.search],
    [t("Context safety net", "上下文安全网"), yes(info.compaction, t("On", "开启"), t("Off", "关闭"))],
    ["MCP", t(`${info.mcp_tools} tools`, `${info.mcp_tools} 个工具`)],
    [t("Workspace allowlist", "工作区白名单"), t(`${roots} root folders`, `${roots} 个根目录`)],
    [t("Access token", "访问口令"), yes(info.token_required, t("On", "已启用"), t("Off (this computer only)", "未启用（仅本机）"))],
  ];
});
</script>

<template>
  <PageFrame :title="t('Tools & diagnostics', '工具与诊断')"
             :lead="t('The same runtime as the terminal: models, tools, search and MCP.', '与命令行共用同一套运行时：模型、工具、检索和 MCP。')">
    <PageSection :title="t('Diagnostics', '环境诊断')"><InfoRows :rows="facts" /></PageSection>
    <PageSection :title="t(`Tools (${tools.length})`, `工具（${tools.length}）`)" :note="t('What the agent can call. Open one to read its full description.', 'Agent 能调用的工具，点开看完整说明。')">
      <template #actions><button type="button" class="icon-btn" :title="t('Refresh', '刷新')" :aria-label="t('Refresh', '刷新')" @click="load">
        <AppIcon name="refresh" :size="14" /></button></template>
      <p class="problem">{{ problem }}</p>
      <div v-if="tools.length" class="group">
        <details v-for="tool in tools" :key="tool.name" class="fold">
          <summary><span class="mono">{{ tool.name }}</span><span class="brief">{{ brief(tool.description) }}</span>
            <span v-if="tool.source === 'mcp'" class="tag">MCP</span>
            <span :class="`badge ${tool.read_only ? 'green' : 'orange'}`">{{ tool.read_only ? t("Read only", "只读") : t("May have side effects", "可能有副作用") }}</span>
            <AppIcon name="chevron" :size="14" class="chev" /></summary>
          <p>{{ tool.description }}</p>
        </details>
      </div>
    </PageSection>
  </PageFrame>
</template>
