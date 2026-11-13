<script setup lang="ts">
// 工具与诊断: the runtime shared with the terminal, and the tool catalog.
import { onMounted, ref } from "vue";
import { api, errorText } from "../api";
import { tokens } from "../format";
import { app } from "../stores/app";
import InfoRows, { type Value } from "./InfoRows.vue";
import PageFrame from "./PageFrame.vue";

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

const info = app.info!;
const facts: [string, Value][] = [
  ["服务", yes(true, "正常", "")],
  ["模型", info.model],
  ["上下文上限", `${tokens(info.context_limit)} Token`],
  ["检索", info.search],
  ["上下文安全网", yes(info.compaction, "开启", "关闭")],
  ["MCP", `${info.mcp_tools} 个工具`],
  ["工作区白名单", `${info.workspaces.length} 个根目录`],
  ["访问口令", yes(info.token_required, "已启用", "未启用（仅本机）")],
];
</script>

<template>
  <PageFrame eyebrow="Workbench" title="工具与诊断" lead="与命令行共用同一套运行时：模型、工具、检索和 MCP。">
    <div class="page-actions"><button type="button" class="ghost" @click="load">刷新状态</button></div>
    <div class="grid">
      <section class="card"><h2>环境诊断</h2><InfoRows :rows="facts" /></section>
      <section class="card">
        <h2>工具目录</h2>
        <p v-if="problem" class="problem">{{ problem }}</p>
        <ul class="tool-list">
          <li v-for="t in tools" :key="t.name">
            <div class="name"><span>{{ t.name }}</span>
              <span :class="`badge ${t.read_only ? 'green' : 'orange'}`">{{ t.read_only ? "只读" : "可能有副作用" }}</span></div>
            <p>{{ t.source === "mcp" ? "MCP · " : "" }}{{ t.description }}</p>
          </li>
        </ul>
      </section>
    </div>
  </PageFrame>
</template>
