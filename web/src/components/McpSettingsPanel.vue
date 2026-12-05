<script setup lang="ts">
// MCP servers (MCP 服务配置, design.md 5.13): add, replace or remove a server; it reconnects at once.
import { onMounted, ref } from "vue";
import { api, errorText, send } from "../api";
import { refreshInfo } from "../stores/app";
import { t } from "../i18n";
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

const status = (s: Server) => (s.error ? t(`Connection failed: ${s.error}`, `连接失败：${s.error}`)
  : s.connected ? t(`Connected · ${s.tools.length} tools`, `已连接 · ${s.tools.length} 个工具`) : t("Not connected", "未连接"));
const nameHint = () => t("Name (lowercase letters, digits, - and _)", "名字（小写字母、数字、- 和 _）");
const argsHint = () => t("Arguments (one per line)", "参数（每行一个）");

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
    problem.value = t(`Not saved: ${errorText(error)}`, `没有保存：${errorText(error)}`);
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <PageFrame eyebrow="Model Context Protocol" :title="t('MCP servers', 'MCP 服务配置')"
             :lead="t('External tools connect through MCP. Add or remove them here; saving reconnects at once, with no restart.',
                      '外部工具通过 MCP 接入。在这里添加或删除，保存后立即重新连接，不用重启。')">
    <div class="grid">
      <section class="card">
        <h2>{{ t("Configured servers", "已配置的服务") }}<button type="button" class="icon-btn" :title="t('Refresh', '刷新')"
          :aria-label="t('Refresh', '刷新')" @click="load">
          <AppIcon name="refresh" :size="14" /></button></h2>
        <p class="muted-line">{{ data ? t(`Config file: ${data.file}`, `配置文件：${data.file}`) : "" }}</p>
        <ul class="action-list">
          <li v-if="data && !data.servers.length" class="empty-hint">{{ t("No MCP servers yet.", "还没有 MCP 服务。") }}</li>
          <li v-for="s in data?.servers || []" :key="s.name" class="action-row">
            <div class="action-head">
              <div class="what"><b>{{ s.name }}</b><small>{{ s.command }} · {{ t(`${s.args} arguments`, `${s.args} 个参数`) }} · {{ status(s) }}</small></div>
              <span :class="`badge ${!s.error && s.connected ? 'green' : 'orange'}`">
                {{ !s.error && s.connected ? (s.read_only ? t("Read only", "只读") : t("May have side effects", "可能有副作用"))
                  : t("Not connected", "未连接") }}</span>
              <button type="button" class="ghost warn" :title="t('Remove from mcp.json and disconnect', '从 mcp.json 删除并断开')" @click="remove(s)">
                {{ armed === s.name ? t("Confirm delete?", "确认删除？") : t("Delete", "删除") }}</button>
            </div>
            <p v-if="s.tools.length" class="muted-line">{{ s.tools.join(t(", ", "、")) }}</p>
          </li>
        </ul>
      </section>
      <section class="card">
        <h2>{{ t("Add or replace a server", "添加或替换一个服务") }}</h2>
        <form class="memory-form" @submit.prevent="save">
          <label class="field edit"><span>{{ nameHint() }}</span>
            <input v-model="f.name" maxlength="32" required :aria-label="nameHint()"></label>
          <label class="field edit"><span>{{ t("Command (such as npx, or an absolute path; saved as an absolute path)",
            "命令（如 npx，或绝对路径；保存时解析成绝对路径）") }}</span>
            <input v-model="f.command" maxlength="1000" required :aria-label="t('Command', '命令')"></label>
          <label class="field edit"><span>{{ argsHint() }}</span>
            <textarea v-model="f.args" rows="3" :aria-label="argsHint()"></textarea></label>
          <label class="memory-toggle"><input v-model="f.readOnly" type="checkbox">{{ t("This server is read only (tick only once you are sure it changes nothing)",
            "这个服务只读（确认它不会改东西再勾）") }}</label>
          <button type="submit" class="primary" :disabled="saving">{{ t("Save and connect", "保存并连接") }}</button>
          <p class="problem">{{ problem }}</p>
        </form>
        <div class="notice">{{ t("Saving starts this program on this computer. Add only servers you trust; their tools are treated as having side effects by default.",
          "保存会在这台电脑上启动这个程序。只添加你信任的服务；默认把它的工具当成可能有副作用。") }}</div>
        <div class="notice calm">{{ t("Servers get only a minimal environment and never see the model's API key; arguments and environment variables are not shown on the page.",
          "服务器只拿到最少的环境变量，看不到模型的 API Key；参数和环境变量不会显示在页面上。") }}</div>
      </section>
    </div>
  </PageFrame>
</template>
