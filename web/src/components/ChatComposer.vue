<script setup lang="ts">
// The message box: text, attachments, model, send; options for the next question below.
import { computed, nextTick, onMounted, ref, watch } from "vue";
import { errorText, post } from "../api";
import { stored } from "../format";
import { t } from "../i18n";
import { app } from "../stores/app";
import type { AttachmentRef, ConversationDetail } from "../types";
import AppIcon from "./AppIcon.vue";
import ComposerOptions from "./ComposerOptions.vue";

const MAX_HEIGHT = 240;
const MAX_FILES = 4;
const ACCEPT = ".txt,.md,.log,.csv,.json,.yaml,.yml,.toml,.xml,.html,.py,.js,.ts,.sql,.ini,.png,.jpg,.jpeg,.webp,.pdf";

const props = defineProps<{ conversation: ConversationDetail | null }>();
const emit = defineEmits<{ send: [question: string] }>();
const text = ref("");
const area = ref<HTMLTextAreaElement | null>(null);
const picker = ref<HTMLInputElement | null>(null);
const problem = ref("");
const canSend = computed(() => !app.busy && Boolean(text.value.trim()));
const models = computed(() => app.info?.models || []);
if (app.model === null) {
  const saved = stored("local", "taw-model");
  app.model = saved && models.value.includes(saved) ? saved : "";
}

function grow() {
  const box = area.value;
  if (!box) return;
  box.style.height = "auto";
  box.style.height = `${Math.min(box.scrollHeight + 2, MAX_HEIGHT)}px`;
  box.style.overflowY = box.scrollHeight > MAX_HEIGHT ? "auto" : "hidden";
}
watch(text, () => nextTick(grow));

function submit() {
  const question = text.value.trim();
  if (!question || app.busy) return;
  text.value = "";
  emit("send", question);
}

function onKey(event: KeyboardEvent) {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    submit();
  }
}

function base64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1] || "");
    reader.onerror = () => reject(new Error(t("Cannot read this file", "读不了这个文件")));
    reader.readAsDataURL(file);
  });
}

async function attach() {
  problem.value = "";
  const chosen = [...(picker.value?.files || [])].slice(0, MAX_FILES - app.files.length);
  for (const file of chosen) {
    try {
      const saved = await post<AttachmentRef>("/attachments", { name: file.name, content_base64: await base64(file) });
      if (!app.files.some((f) => f.sha256 === saved.sha256)) app.files.push(saved);
    } catch (error) {
      problem.value = t(`${file.name} was not attached: ${errorText(error)}`, `${file.name} 没附上：${errorText(error)}`);
    }
  }
  if (picker.value) picker.value.value = "";
}

function pickModel(value: string) {
  app.model = value;
  stored("local", "taw-model", value);
}

function fill(value: string) {
  text.value = value;
  nextTick(() => { area.value?.focus(); area.value?.setSelectionRange(value.length, value.length); });
}
const focus = () => area.value?.focus();
onMounted(() => { grow(); focus(); });
watch(() => app.composerFocus, () => nextTick(focus));
defineExpose({ fill, focus });
</script>

<template>
  <form class="composer" @submit.prevent="submit">
    <textarea ref="area" v-model="text" rows="1" maxlength="20000" :aria-label="t('Question', '问题')"
              :placeholder="props.conversation ? t('Follow up, or ask something new…', '继续追问，或提出新的问题…')
                : t('Describe a task, or ask anything…', '描述一个任务，或提出任何问题…')"
              @keydown="onKey"></textarea>
    <div class="composer-bar">
      <div class="attachments">
        <input ref="picker" type="file" multiple :accept="ACCEPT" hidden @change="attach">
        <button type="button" class="ghost icon-only" :disabled="app.files.length >= MAX_FILES"
                :title="t('Attach files (text, PDF, or PNG / JPEG / WebP images; up to 4)', '附加文件（文本或 PNG / JPEG / WebP 图片，最多 4 个）')"
                :aria-label="t('Attach files (text, PDF, or PNG / JPEG / WebP images; up to 4)', '附加文件（文本或 PNG / JPEG / WebP 图片，最多 4 个）')" @click="picker?.click()">
          <AppIcon name="clip" :size="15" /></button>
        <span class="chips">
          <span v-for="(file, index) in app.files" :key="file.sha256" class="chip">
            {{ { image: "🖼", document: "📕" }[file.kind || ""] || "📄" }} {{ file.name }}
            <button type="button" class="chip-x" :title="t(`Remove ${file.name}`, `不附 ${file.name}`)" :aria-label="t(`Remove ${file.name}`, `不附 ${file.name}`)"
                    @click="app.files.splice(index, 1)">×</button>
          </span>
        </span>
        <span class="problem">{{ problem }}</span>
      </div>
      <label class="model">
        <AppIcon name="spark" :size="14" />
        <span v-if="models.length < 2" :title="t('Set the model under Providers', '模型在 Provider 配置里设定')">{{ app.info?.model || t("Model", "模型") }}</span>
        <select v-else :aria-label="t('Model', '模型')" :value="app.model"
                :title="t('Auto: filter by hard requirements, then score by rules and measured results; or pin one', '自动：先按硬条件筛选，再按规则和实测战绩打分；也可以固定一个')"
                @change="pickModel(($event.target as HTMLSelectElement).value)">
          <option value="">{{ t("Auto-pick model", "自动选模型") }}</option>
          <option v-for="name in models" :key="name" :value="name">{{ name }}</option>
        </select>
      </label>
      <button type="submit" class="send" :disabled="!canSend" :title="t('Send', '发送')" :aria-label="t('Send', '发送')">
        <AppIcon name="arrow" :size="16" /></button>
    </div>
    <ComposerOptions :conversation="props.conversation" />
  </form>
</template>
