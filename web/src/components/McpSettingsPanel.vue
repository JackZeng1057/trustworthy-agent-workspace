<script setup lang="ts">
// MCP 服务配置 (design.md 5.13): add, replace or remove a server; it reconnects at once.
import { onMounted, ref } from "vue";
import { api, errorText, send } from "../api";
import { refreshInfo } from "../stores/app";
import AppIcon from "./AppIcon.vue";
import PageFrame from "./PageFrame.vue";

interface Server { name: string; command: string; args: number; connected: boolean; error?: string; read_only: boolean;
  tools: string[] }
const data = ref<{ file: string; servers: Server[] } | null>(null);
const armed = ref<string | null>(null);
const f = ref({ name: "", command: "", args: "", readOnly: false });
const problem = ref("");
const saving = ref(false);

async function load() { data.value = await api("/ui/config/mcp"); }
onMounted(load);

const status = (s: Server) => (s.error ? `连接失败：${s.error}` : s.connected ? `已连接 · ${s.tools.length} 个工具` : "未连接");

async function remove(s: Server) { // the second click confirms
  if (armed.value !== s.name) { armed.value = s.name; return; }
  await send("DELETE", `/ui/config/mcp/${s.name}`);
  await refreshInfo();
  await load();
}

async function save() {
  problem.value = "";
  saving.value = true;
  try {
    const args = f.value.args.split("\n").map((s) => s.trim()).filter(Boolean);
    await send("PUT", `/ui/config/mcp/${f.value.name.trim()}`, { command: f.value.command.trim(), args, read_only: f.value.readOnly });
    f.value = { name: "", command: "", args: "", readOnly: false };
    await refreshInfo();
    await load();
  } catch (error) {
    problem.value = `没有保存：${errorText(error)}`;
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <PageFrame eyebrow="Model Context Protocol" title="MCP 服务配置"
             lead="外部工具通过 MCP 接入。在这里添加或删除，保存后立即重新连接，不用重启。">
    <div class="grid">
      <section class="card">
        <h2>已配置的服务<button type="button" class="icon-btn" title="刷新" aria-label="刷新" @click="load">
          <AppIcon name="refresh" :size="14" /></button></h2>
        <p class="muted-line">{{ data ? `配置文件：${data.file}` : "" }}</p>
        <ul class="action-list">
          <li v-if="data && !data.servers.length" class="empty-hint">还没有 MCP 服务。</li>
          <li v-for="s in data?.servers || []" :key="s.name" class="action-row">
            <div class="action-head">
              <div class="what"><b>{{ s.name }}</b><small>{{ s.command }} · {{ s.args }} 个参数 · {{ status(s) }}</small></div>
              <span :class="`badge ${!s.error && s.connected ? 'green' : 'orange'}`">
                {{ !s.error && s.connected ? (s.read_only ? "只读" : "可能有副作用") : "未连接" }}</span>
              <button type="button" class="ghost warn" title="从 mcp.json 删除并断开" @click="remove(s)">
                {{ armed === s.name ? "确认删除？" : "删除" }}</button>
            </div>
            <p v-if="s.tools.length" class="muted-line">{{ s.tools.join("、") }}</p>
          </li>
        </ul>
      </section>
      <section class="card">
        <h2>添加或替换一个服务</h2>
        <form class="memory-form" @submit.prevent="save">
          <label class="field edit"><span>名字（小写字母、数字、- 和 _）</span>
            <input v-model="f.name" maxlength="32" required aria-label="名字（小写字母、数字、- 和 _）"></label>
          <label class="field edit"><span>命令（如 npx，或绝对路径；保存时解析成绝对路径）</span>
            <input v-model="f.command" maxlength="1000" required aria-label="命令"></label>
          <label class="field edit"><span>参数（每行一个）</span>
            <textarea v-model="f.args" rows="3" aria-label="参数（每行一个）"></textarea></label>
          <label class="memory-toggle"><input v-model="f.readOnly" type="checkbox">这个服务只读（确认它不会改东西再勾）</label>
          <button type="submit" class="primary" :disabled="saving">保存并连接</button>
          <p class="problem">{{ problem }}</p>
        </form>
        <div class="notice">保存会在这台电脑上启动这个程序。只添加你信任的服务；默认把它的工具当成可能有副作用。</div>
        <div class="notice calm">服务器只拿到最少的环境变量，看不到模型的 API Key；参数和环境变量不会显示在页面上。</div>
      </section>
    </div>
  </PageFrame>
</template>
