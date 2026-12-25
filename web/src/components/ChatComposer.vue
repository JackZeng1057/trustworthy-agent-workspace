<script setup lang="ts">
// The message box: text, attachments, rules, helpers, model, send or stop; the workspace below.
import { computed, nextTick, onMounted, ref, watch } from "vue";
import { errorText, post } from "../api";
import { stored } from "../format";
import { t } from "../i18n";
import { app, go } from "../stores/app";
import { runningItem, stop } from "../stores/chat";
import type { AttachmentRef, ConversationDetail } from "../types";
import AppIcon from "./AppIcon.vue";
import ComposerOptions from "./ComposerOptions.vue";
import ComposerRules from "./ComposerRules.vue";
import HelperSwitch from "./HelperSwitch.vue";
import MenuPicker, { type Choice } from "./MenuPicker.vue";

const MAX_HEIGHT = 240;
const MAX_FILES = 4;
const ACCEPT = ".txt,.md,.log,.csv,.json,.yaml,.yml,.toml,.xml,.html,.py,.js,.ts,.sql,.ini,.png,.jpg,.jpeg,.webp,.pdf";

const props = defineProps<{ conversation: ConversationDetail | null }>();
const emit = defineEmits<{ send: [question: string] }>();
const text = ref(app.draft); // kept over a trip to the settings
app.draft = "";
const area = ref<HTMLTextAreaElement | null>(null);
const picker = ref<HTMLInputElement | null>(null);
const problem = ref("");
const canSend = computed(() => !app.busy && Boolean(text.value.trim()));
const models = computed(() => app.info?.models || []);
// With one model there is nothing to pick, but the menu still opens and leads to where it is changed.
const choices = computed((): Choice[] => models.value.length < 2 ? [{ value: "", label: app.info?.model || t("Model", "模型") }] : [
  { value: "", label: t("Auto-pick model", "自动选模型"),
    note: t("Filters by hard requirements, then scores by rules and measured results", "先按硬条件筛选，再按规则和实测战绩打分") },
  ...models.value.map((name) => ({ value: name, label: name })),
]);
const live = computed(() => (app.waiting ? undefined : runningItem())); // what the stop button stops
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

async function halt() {
  problem.value = "";
  try {
    if (live.value) await stop(live.value);
  } catch (error) {
    problem.value = t(`Could not stop it: ${errorText(error)}`, `没能停下：${errorText(error)}`);
  }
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

function toProviders() {
  app.draft = text.value;
  go("provider");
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
    <div class="composer-box">
      <div v-if="app.files.length" class="attachments">
        <span v-for="(file, index) in app.files" :key="file.sha256" class="chip">
          <AppIcon :name="file.kind === 'image' ? 'image' : 'file'" :size="13" /><span>{{ file.name }}</span>
          <button type="button" class="chip-x" :title="t(`Remove ${file.name}`, `不附 ${file.name}`)" :aria-label="t(`Remove ${file.name}`, `不附 ${file.name}`)"
                  @click="app.files.splice(index, 1)"><AppIcon name="close" :size="12" /></button>
        </span>
      </div>
      <textarea ref="area" v-model="text" rows="1" maxlength="20000" :aria-label="t('Question', '问题')"
                :placeholder="props.conversation ? t('Follow up, or ask something new…', '继续追问，或提出新的问题…')
                  : t('Describe a task, or ask anything…', '描述一个任务，或提出任何问题…')"
                @keydown="onKey"></textarea>
      <p v-if="problem" class="composer-problem" role="alert">{{ problem }}</p>
      <div class="composer-bar">
        <input ref="picker" type="file" multiple :accept="ACCEPT" hidden @change="attach">
        <button type="button" class="icon-btn" :disabled="app.files.length >= MAX_FILES"
                :title="t('Attach files (text, PDF, or PNG / JPEG / WebP images; up to 4)', '附加文件（文本、PDF 或 PNG / JPEG / WebP 图片，最多 4 个）')"
                :aria-label="t('Attach files (text, PDF, or PNG / JPEG / WebP images; up to 4)', '附加文件（文本、PDF 或 PNG / JPEG / WebP 图片，最多 4 个）')" @click="picker?.click()">
          <AppIcon name="clip" /></button>
        <ComposerRules :conversation="props.conversation" />
        <HelperSwitch />
        <div class="composer-go">
          <MenuPicker end :label="t('Model', '模型')" icon="model" :choices="choices" :model-value="app.model"
                      :more="t('Change provider or add models', '换服务商或添加模型')" @more="toProviders" @update:model-value="pickModel" />
          <button v-if="live" type="button" class="send halt" :disabled="live.stopping" :title="live.stopping ? t('Stopping…', '正在停…') : t('Stop', '停止')"
                  :aria-label="live.stopping ? t('Stopping…', '正在停…') : t('Stop', '停止')" @click="halt"><AppIcon name="stop" :size="12" /></button>
          <button v-else type="submit" class="send" :disabled="!canSend" :title="t('Send', '发送')" :aria-label="t('Send', '发送')">
            <AppIcon name="arrow" :size="18" /></button>
        </div>
      </div>
    </div>
    <ComposerOptions :conversation="props.conversation" />
  </form>
</template>
