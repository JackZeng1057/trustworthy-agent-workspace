<script setup lang="ts">
// Project files (项目文件): browse a workspace and preview its text files (read-only).
import { computed, onMounted, ref } from "vue";
import { api, errorText } from "../api";
import { bytes, folderName, stored } from "../format";
import { t } from "../i18n";
import { app } from "../stores/app";
import AppIcon from "./AppIcon.vue";
import MarkdownContent from "./MarkdownContent.vue";
import HintLine from "./HintLine.vue";
import PageFrame from "./PageFrame.vue";

interface Entry { path: string; bytes: number }
interface Shown { path: string; bytes: number; text: string; truncated: boolean }
const roots = app.info!.workspaces;
const saved = stored("local", "taw-files-root");
const root = ref(saved && roots.includes(saved) ? saved : roots[0] || "");
const files = ref<Entry[]>([]);
const filter = ref("");
const active = ref("");
const shown = ref<Shown | null>(null);
const note = ref<[string, string] | null>(null); // null: the default hint, in the current language
const reading = ref(false);
const listed = computed(() => files.value.filter((f) => f.path.toLowerCase().includes(filter.value.trim().toLowerCase())));

async function load() {
  stored("local", "taw-files-root", root.value);
  files.value = [];
  shown.value = null;
  if (!root.value) return;
  try {
    files.value = (await api<{ files: Entry[] }>(`/ui/files?workspace=${encodeURIComponent(root.value)}`)).files;
  } catch (error) {
    note.value = [t("Cannot open this workspace", "打不开这个工作区"), errorText(error)];
  }
}
onMounted(load);

async function open(path: string) {
  active.value = path;
  reading.value = true;
  try {
    shown.value = await api<Shown>(`/ui/file?workspace=${encodeURIComponent(root.value)}&path=${encodeURIComponent(path)}`);
  } catch (error) {
    shown.value = null;
    note.value = [t("Cannot read this file", "读不了这个文件"), errorText(error)];
  } finally {
    reading.value = false;
  }
}
</script>

<template>
  <PageFrame wide :title="t('Project files', '项目文件')"
             :lead="t('Browse the text files the agent can read in a workspace, and view them (read only).', '浏览工作区里 Agent 能读到的文本文件，查看内容（只读）。')">
    <template v-if="roots.length" #actions>
      <select v-model="root" class="select short" :title="root" :aria-label="t('Project', '当前项目')" @change="load"><option v-for="r in roots" :key="r" :value="r">{{ folderName(r) }}</option></select>
    </template>
    <HintLine v-if="!roots.length" icon="alert" tone="orange">{{ t("No workspace allowlist is set. Files appear here once taw-api starts with TAW_WORKSPACES.",
      "没有配置工作区白名单。启动 taw-api 时设置 TAW_WORKSPACES 后，这里才有文件。") }}</HintLine>
    <div v-else class="files">
      <div class="file-list">
        <input v-model="filter" class="line-input" type="search" :placeholder="t('Filter files…', '筛选文件…')" :aria-label="t('Filter files…', '筛选文件…')">
        <ul>
          <li v-for="f in listed" :key="f.path">
            <button type="button" :class="{ active: active === f.path }" :title="f.path" @click="open(f.path)">
              <AppIcon name="file" :size="14" /><span>{{ f.path }}</span><small>{{ bytes(f.bytes) }}</small></button>
          </li>
          <li v-if="!listed.length" class="empty">{{ filter.trim() ? t("No matching files", "没有匹配的文件") : t("This workspace has no readable text files", "这个工作区没有可读的文本文件") }}</li>
        </ul>
      </div>
      <div class="preview">
        <div v-if="reading" class="placeholder">{{ t("Reading…", "读取中…") }}</div>
        <template v-else-if="shown">
          <div class="head"><span class="mono">{{ shown.path }}</span>
            <span>{{ bytes(shown.bytes) }}{{ shown.truncated ? t(" · first 256 KB only", " · 只显示前 256 KB") : "" }}</span></div>
          <div class="body">
            <MarkdownContent v-if="shown.path.toLowerCase().endsWith('.md')" :text="shown.text" />
            <pre v-else class="mono">{{ shown.text }}</pre></div>
        </template>
        <div v-else class="placeholder"><AppIcon name="file" :size="28" /><p>{{ note ? note[0] : t("Pick a file to read it here", "选一个文件，在这里查看") }}</p>
          <small>{{ note ? note[1] : t("Text files up to 256 KB can be previewed.", "支持预览 256 KB 以内的文本文件。") }}</small></div>
      </div>
    </div>
  </PageFrame>
</template>
