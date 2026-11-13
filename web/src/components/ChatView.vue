<script setup lang="ts">
// The conversation page: welcome and starters, or the turns with the composer docked below.
import { computed, nextTick, ref, watch } from "vue";
import { errorText, Unauthorized } from "../api";
import { app } from "../stores/app";
import { ask, loadConversation } from "../stores/chat";
import type { Item } from "../types";
import AppIcon from "./AppIcon.vue";
import ChatComposer from "./ChatComposer.vue";
import ChatTurn from "./ChatTurn.vue";
import ChatWelcome from "./ChatWelcome.vue";

const STARTERS: [string, string, string][] = [
  ["code", "了解项目", "概括这个工作区：有哪些文件，各自讲什么？"],
  ["search", "查找信息", "在工作区里查找："],
  ["check", "统计数量", "统计某个文件里含某段文字的行数："],
];
const composer = ref<InstanceType<typeof ChatComposer> | null>(null);
const pending = ref<Item[]>([]); // a first question before its conversation exists
const problem = ref("");

watch(() => app.route.id, async (id) => {
  problem.value = "";
  pending.value = [];
  try {
    await loadConversation(id);
  } catch (error) {
    if (!(error instanceof Unauthorized)) problem.value = `打不开这个对话：${errorText(error)}`;
  }
  scrollDown(true);
}, { immediate: true });

const turns = computed(() => app.current?.items || pending.value);
// Anything that grows the page: new turns, steps, streamed text.
const growth = computed(() => turns.value.map((t) => `${t.steps.length}:${t.draft?.length || 0}:${t.status}`).join());
watch(growth, () => scrollDown());

function scrollDown(force = false) {
  nextTick(() => {
    const view = document.querySelector<HTMLElement>(".view");
    if (view && (force || view.scrollHeight - view.scrollTop - view.clientHeight < 200)) view.scrollTop = view.scrollHeight;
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
      <div class="chat-inner">
        <template v-if="app.current || pending.length">
          <ChatTurn v-for="(item, i) in turns" :key="item.task_id || i" :item="item" />
        </template>
        <template v-if="!app.current">
          <ChatWelcome v-if="!pending.length" />
          <ChatComposer ref="composer" :conversation="null" @send="send" />
          <div class="starters">
            <button v-for="[icon, label, text] in STARTERS" :key="label" type="button" @click="composer?.fill(text)">
              <AppIcon :name="icon" :size="14" />{{ label }}</button>
          </div>
          <div class="hint">Enter 发送 · Shift+Enter 换行</div>
        </template>
      </div>
    </div>
    <div v-if="app.current" class="composer-dock">
      <ChatComposer :conversation="app.current" @send="send" />
      <div class="hint">Enter 发送 · Shift+Enter 换行 · 同一个对话里会带上前面的问答</div>
    </div>
  </div>
</template>
