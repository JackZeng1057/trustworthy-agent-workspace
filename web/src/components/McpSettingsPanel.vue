<script setup lang="ts">
// MCP servers (MCP 服务配置, design.md 5.13): add, replace or remove a server; it reconnects at once.
import { onMounted, ref } from "vue";
import { api, errorText, send } from "../api";
import { refreshInfo } from "../stores/app";
import { t } from "../i18n";
import AppIcon from "./AppIcon.vue";
import HintLine from "./HintLine.vue";
import PageFrame from "./PageFrame.vue";
import PageSection from "./PageSection.vue";

interface Server { name: string; command: string; args: number; connected: boolean; error?: string; read_only: boolean;
  tools: string[] }
const data = ref<{ file: string; servers: Server[] } | null>(null);
const armed = ref<string | null>(null);
const f = ref({ name: "", command: "", args: "", readOnly: false });
const problem = ref("");
const saving = ref(false);
const adding = ref(false);

async function load() { data.value = await api("/ui/config/mcp"); }
onMounted(load);

const status = (s: Server) => (s.error ? t(`Connection failed: ${s.error}`, `连接失败：${s.error}`)
  : s.connected ? t(`Connected · ${s.tools.length} tools`, `已连接 · ${s.tools.length} 个工具`) : t("Not connected", "未连接"));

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
    adding.value = false;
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
  <PageFrame :title="t('MCP servers', 'MCP 服务')"
             :lead="t('External tools connect through MCP. Add or remove them here; saving reconnects at once, with no restart.',
                      '外部工具通过 MCP 接入。在这里添加或删除，保存后立即重新连接，不用重启。')">
    <template #actions>
      <button v-if="!adding" type="button" class="primary" @click="adding = true"><AppIcon name="plus" :size="14" />{{ t("Add server", "添加服务") }}</button>
    </template>

    <PageSection v-if="adding" :title="t('Add or replace a server', '添加或替换一个服务')">
      <form class="group" @submit.prevent="save">
        <div class="form">
          <div class="form-row">
            <label class="field"><span>{{ t("Name", "名字") }}</span>
              <input v-model="f.name" maxlength="32" required autofocus placeholder="filesystem">
              <small>{{ t("Lowercase letters, digits, - and _. The name of an existing server replaces it.", "小写字母、数字、- 和 _。填已有的名字会替换它。") }}</small></label>
            <label class="field"><span>{{ t("Command", "命令") }}</span>
              <input v-model="f.command" maxlength="1000" required placeholder="npx">
              <small>{{ t("A command such as npx, or an absolute path; saved as an absolute path.", "如 npx，或绝对路径；保存时解析成绝对路径。") }}</small></label>
          </div>
          <label class="field"><span>{{ t("Arguments", "参数") }}</span>
            <textarea v-model="f.args" class="mono" rows="3" :placeholder="t('One per line', '每行一个')"></textarea></label>
          <label class="check"><input v-model="f.readOnly" type="checkbox">
            <span>{{ t("This server is read only", "这个服务只读") }}<small>{{ t("Tick only once you are sure it changes nothing. Otherwise its tools are treated as having side effects.",
              "确认它不会改东西再勾；不勾时，它的工具都当成可能有副作用。") }}</small></span></label>
          <HintLine icon="alert" tone="orange">{{ t("Saving starts this program on this computer. Add only servers you trust.", "保存会在这台电脑上启动这个程序，只添加你信任的服务。") }}</HintLine>
          <p class="problem">{{ problem }}</p>
          <div class="form-bar">
            <button type="submit" class="primary" :disabled="saving">{{ saving ? t("Connecting…", "连接中…") : t("Save and connect", "保存并连接") }}</button>
            <button type="button" class="ghost" @click="adding = false">{{ t("Cancel", "取消") }}</button></div>
        </div>
      </form>
    </PageSection>

    <PageSection :title="t('Configured servers', '已配置的服务')">
      <template #actions><button type="button" class="icon-btn" :title="t('Refresh', '刷新')" :aria-label="t('Refresh', '刷新')" @click="load">
        <AppIcon name="refresh" :size="14" /></button></template>
      <ul class="group">
        <li v-if="data && !data.servers.length" class="empty">{{ t("No MCP servers yet.", "还没有 MCP 服务。") }}</li>
        <li v-for="s in data?.servers || []" :key="s.name" class="row">
          <div class="row-main">
            <div class="what"><b>{{ s.name }}</b><small>{{ s.command }} · {{ t(`${s.args} arguments`, `${s.args} 个参数`) }} · {{ status(s) }}</small>
              <small v-if="s.tools.length">{{ s.tools.join(t(", ", "、")) }}</small></div>
            <span :class="`badge ${!s.error && s.connected ? 'green' : 'orange'}`">
              {{ !s.error && s.connected ? (s.read_only ? t("Read only", "只读") : t("May have side effects", "可能有副作用"))
                : t("Not connected", "未连接") }}</span>
            <div class="acts"><button type="button" class="bare" :class="{ danger: armed === s.name }" :title="t('Remove from mcp.json and disconnect', '从 mcp.json 删除并断开')" @click="remove(s)">
              {{ armed === s.name ? t("Confirm delete?", "确认删除？") : t("Delete", "删除") }}</button></div>
          </div>
        </li>
      </ul>
      <HintLine icon="shield">{{ t("Servers get only a minimal environment and never see the model's API key; arguments and environment variables are not shown on the page.",
        "服务只拿到最少的环境变量，看不到模型的 API Key；参数和环境变量不会显示在页面上。") }}</HintLine>
      <HintLine v-if="data" icon="file">{{ t(`Config file: ${data.file}`, `配置文件：${data.file}`) }}</HintLine>
    </PageSection>
  </PageFrame>
</template>
