<script setup lang="ts">
// The conversation page: welcome and starters, or the turns with the composer docked below.
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from "vue";
import { errorText, Unauthorized } from "../api";
import { t } from "../i18n";
import { app, chooseHelpers } from "../stores/app";
import { ask, loadConversation } from "../stores/chat";
import type { Item } from "../types";
import type { IconName } from "../icons";
import AppIcon from "./AppIcon.vue";
import ChatComposer from "./ChatComposer.vue";
import ChatTurn from "./ChatTurn.vue";
import ChatWelcome from "./ChatWelcome.vue";

interface Starter { icon: IconName; name: string; note: string; text: string; helpers?: boolean }
const starters = computed((): Starter[] => [
  { icon: "explore", name: t("Explore the project", "了解项目"), note: t("What is here and what each part does", "有哪些文件，各自讲什么"),
    text: t("Summarize this workspace: which files are there, and what is each about?", "概括这个工作区：有哪些文件，各自讲什么？") },
  { icon: "search", name: t("Find something", "查找信息"), note: t("Answers cite the file and line", "回答会注明文件和行号"),
    text: t("Search the workspace for: ", "在工作区里查找：") },
  ...(app.info?.helpers ? [{ icon: "team" as const, name: t("Split it among helpers", "分给几个助手"), helpers: true,
    note: t("Up to 3 look at different parts at once", "最多 3 个同时看不同的部分"),
    text: t("Look at three sides of this project and compare them: structure, tests, security", "分三方面看这个项目，再放在一起讲：结构、测试、安全") }] : []),
]);
function start(s: Starter) {
  if (s.helpers) chooseHelpers("on");
  composer.value?.fill(s.text);
}
const composer = ref<InstanceType<typeof ChatComposer> | null>(null);
const pending = ref<Item[]>([]); // a first question before its conversation exists
const problem = ref("");

watch(() => app.route.id, async (id) => {
  problem.value = "";
  pending.value = [];
  try {
    await loadConversation(id);
  } catch (error) {
    if (!(error instanceof Unauthorized)) problem.value = t(`Cannot open this conversation: ${errorText(error)}`, `打不开这个对话：${errorText(error)}`);
  }
  scrollDown(true);
}, { immediate: true });

const turns = computed(() => app.current?.items || pending.value);
// Anything that grows the page: new turns, steps, streamed text.
const growth = computed(() => turns.value.map((t) => `${t.steps.length}:${t.draft?.length || 0}:${t.helpers?.length || 0}:${t.status}`).join());
watch(growth, () => scrollDown());

// Follow the text as it grows, until the reader scrolls up; back at the end, follow again.
let following = true;
let lastTop = 0;
const sheet = () => document.querySelector<HTMLElement>(".view");

function onScroll() {
  const view = sheet();
  if (!view) return;
  if (view.scrollHeight - view.scrollTop - view.clientHeight < 24) following = true;
  else if (view.scrollTop < lastTop) following = false;
  lastTop = view.scrollTop;
}
onMounted(() => sheet()?.addEventListener("scroll", onScroll, { passive: true }));
onUnmounted(() => sheet()?.removeEventListener("scroll", onScroll));

function scrollDown(force = false) {
  if (force) following = true;
  if (!following) return;
  nextTick(() => {
    const view = sheet();
    if (view) view.scrollTop = view.scrollHeight;
  });
}

function send(question: string) {
  void ask(question, pending.value);
  scrollDown(true);
}
</script>

<template>
  <p v-if="problem" class="problem page">{{ problem }}</p>
  <div v-else class="chat">
    <div class="chat-scroll">
      <div class="chat-inner" :class="{ fresh: !app.current && !pending.length }">
        <template v-if="app.current || pending.length">
          <ChatTurn v-for="(item, i) in turns" :key="item.task_id || i" :item="item" :latest="i === turns.length - 1" />
        </template>
        <template v-if="!app.current">
          <ChatWelcome v-if="!pending.length" />
          <ChatComposer ref="composer" :conversation="null" @send="send" />
          <div class="starters">
            <button v-for="s in starters" :key="s.name" type="button" :title="s.note" @click="start(s)">
              <AppIcon :name="s.icon" :size="15" />{{ s.name }}</button>
          </div>
        </template>
      </div>
    </div>
    <div v-if="app.current" class="composer-dock">
      <ChatComposer :conversation="app.current" @send="send" />
    </div>
  </div>
</template>
