<script setup lang="ts">
// The shell: sidebar, top bar, the page for the URL, run drawer, search and
// the access-token box. State lives in stores/; this file only lays things out and routes.
import { computed, onMounted, onUnmounted, ref, watch, type Component } from "vue";
import { api, errorText, link, Offline, Unauthorized } from "./api";
import { lang, t } from "./i18n";
import { app, isSetting, narrow, parseRoute, refreshConversations } from "./stores/app";
import type { Info, Page } from "./types";
import AccessGate from "./components/AccessGate.vue";
import ChatSidebar from "./components/ChatSidebar.vue";
import ChatTopbar from "./components/ChatTopbar.vue";
import ChatView from "./components/ChatView.vue";
import FileActionsPanel from "./components/FileActionsPanel.vue";
import GovernancePanels from "./components/GovernancePanels.vue";
import McpSettingsPanel from "./components/McpSettingsPanel.vue";
import MemoryPanel from "./components/MemoryPanel.vue";
import ProjectFilesPanel from "./components/ProjectFilesPanel.vue";
import ProviderSettingsPanel from "./components/ProviderSettingsPanel.vue";
import RunInspector from "./components/RunInspector.vue";
import SearchOverlay from "./components/SearchOverlay.vue";
import SettingsNav from "./components/SettingsNav.vue";
import SkillsPanel from "./components/SkillsPanel.vue";
import WorkbenchPanel from "./components/WorkbenchPanel.vue";

const VIEWS: Record<Page, Component> = { chat: ChatView, tools: WorkbenchPanel, files: ProjectFilesPanel,
  actions: FileActionsPanel, memory: MemoryPanel, skills: SkillsPanel, mcp: McpSettingsPanel,
  safety: GovernancePanels, provider: ProviderSettingsPanel };
const visits = ref(0); // a new key on every route event, so choosing a page again reloads it
const sheet = ref<HTMLElement | null>(null);
const isNarrow = ref(narrow());
const view = computed(() => VIEWS[app.route.page]);

async function boot() {
  try {
    app.info = await api<Info>("/ui/info");
    app.problem = "";
  } catch (error) {
    if (error instanceof Offline) app.problem = errorText(error);
    else if (!(error instanceof Unauthorized)) app.problem = t(`Cannot reach the TAW service: ${errorText(error)}`, `连不上 TAW 服务：${errorText(error)}`);
    return;
  }
  await refreshConversations();
  route();
}

function route() {
  app.route = parseRoute();
  if (app.route.page !== "chat") { app.inspecting = null; app.current = null; }
  visits.value += 1;
  if (app.route.page !== "chat") sheet.value?.scrollTo(0, 0); // a page opens at its top
}

function keys(event: KeyboardEvent) {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
    event.preventDefault();
    app.searchOpen = true;
  }
  if (event.key === "Escape") { app.searchOpen = false; app.inspecting = null; }
}
const resized = () => { isNarrow.value = narrow(); };

// A new language: texts the server writes (labels, check lines, errors) are fetched again
// in it. The open page reloads too, unless a question is running there (design.md 9.74).
watch(lang, async () => {
  try {
    app.info = await api<Info>("/ui/info");
  } catch {
    return; /* link.online and the problem line already say why */
  }
  await refreshConversations();
  if (!app.busy) visits.value += 1;
});

// While the server does not answer, ask again every few seconds, so the status comes back
// by itself once taw-api runs again (and a page that never loaded gets loaded).
let recheck = 0;
async function reconnect() {
  if (link.online) return;
  try {
    await api("/health");
    if (app.problem) await boot();
  } catch {
    /* still away */
  }
}

onMounted(() => {
  window.addEventListener("hashchange", route);
  window.addEventListener("resize", resized);
  document.addEventListener("keydown", keys);
  void boot();
  recheck = window.setInterval(reconnect, 5000);
});
onUnmounted(() => {
  window.removeEventListener("hashchange", route);
  window.removeEventListener("resize", resized);
  document.removeEventListener("keydown", keys);
  window.clearInterval(recheck);
});
</script>

<template>
  <div class="shell" :class="{ collapsed: app.collapsed, 'side-open': app.sideOpen }">
    <ChatSidebar />
    <div class="scrim" @click="app.sideOpen = false"></div>
    <div class="main">
      <ChatTopbar :show-toggle="isNarrow || app.collapsed" />
      <section ref="sheet" class="view">
        <p v-if="app.problem" class="problem page">{{ app.problem }}</p>
        <div v-else-if="app.info" :class="{ settings: isSetting(app.route.page), stage: app.route.page === 'chat' }">
          <SettingsNav v-if="isSetting(app.route.page)" />
          <component :is="view" :key="`${app.route.page}-${visits}`" />
        </div>
      </section>
    </div>
    <RunInspector v-if="app.inspecting" />
  </div>
  <SearchOverlay />
  <AccessGate @unlocked="boot" />
</template>
