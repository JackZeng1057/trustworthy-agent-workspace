<script setup lang="ts">
// 项目文件: browse a workspace and preview its text files (read-only).
import { computed, onMounted, ref } from "vue";
import { api, errorText } from "../api";
import { bytes, folderName, stored } from "../format";
import { app } from "../stores/app";
import AppIcon from "./AppIcon.vue";
import MarkdownContent from "./MarkdownContent.vue";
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
const note = ref<[string, string]>(["选择一个文件", "支持预览 256 KB 以内的文本文件。"]);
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
    note.value = ["打不开这个工作区", errorText(error)];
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
    note.value = ["读不了这个文件", errorText(error)];
  } finally {
    reading.value = false;
  }
}
</script>

<template>
  <PageFrame eyebrow="Project files" title="项目文件" lead="浏览工作区里 Agent 能读到的文本文件，查看内容（只读）。">
    <div v-if="!roots.length" class="notice">没有配置工作区白名单。启动 taw-api 时设置 TAW_WORKSPACES 后，这里才有文件。</div>
    <template v-else>
      <div class="files-bar">
        <span>当前项目</span>
        <select v-model="root" @change="load"><option v-for="r in roots" :key="r" :value="r">{{ folderName(r) }}</option></select>
        <span class="path mono">{{ root }}</span>
      </div>
      <div class="files">
        <div class="file-list">
          <input v-model="filter" type="search" placeholder="筛选文件…">
          <ul>
            <li v-for="f in listed" :key="f.path">
              <button type="button" :class="{ active: active === f.path }" :title="f.path" @click="open(f.path)">
                <AppIcon name="file" :size="14" /><span>{{ f.path }}</span><small>{{ bytes(f.bytes) }}</small></button>
            </li>
            <li v-if="!listed.length">{{ filter.trim() ? "没有匹配的文件" : "这个工作区没有可读的文本文件" }}</li>
          </ul>
        </div>
        <div class="preview">
          <p v-if="reading">读取中…</p>
          <template v-else-if="shown">
            <div class="head"><span class="mono">{{ shown.path }}</span>
              <span>{{ bytes(shown.bytes) }}{{ shown.truncated ? " · 只显示前 256 KB" : "" }}</span></div>
            <MarkdownContent v-if="shown.path.toLowerCase().endsWith('.md')" :text="shown.text" />
            <pre v-else class="mono">{{ shown.text }}</pre>
          </template>
          <div v-else class="placeholder"><div><AppIcon name="file" :size="28" /><p>{{ note[0] }}</p><small>{{ note[1] }}</small></div></div>
        </div>
      </div>
    </template>
  </PageFrame>
</template>
