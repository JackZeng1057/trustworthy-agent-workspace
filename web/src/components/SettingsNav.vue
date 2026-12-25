<script setup lang="ts">
// The settings pages, listed beside the open one.
import { computed } from "vue";
import type { IconName } from "../icons";
import { t } from "../i18n";
import { app, go, PAGES } from "../stores/app";
import type { Page } from "../types";
import AppIcon from "./AppIcon.vue";

const pages = computed((): [Page, IconName][] => [["provider", "model"], ["memory", "memory"], ["skills", "skills"],
  ["mcp", "plug"], ["tools", "tools"], ["safety", "shield"]]);
</script>

<template>
  <nav class="settings-nav" :aria-label="t('Settings', '设置')">
    <h2>{{ t("Settings", "设置") }}</h2>
    <button v-for="[page, icon] in pages" :key="page" type="button" class="place-btn" :class="{ active: app.route.page === page }"
            :aria-current="app.route.page === page ? 'page' : undefined" @click="go(page)">
      <AppIcon :name="icon" /><span>{{ PAGES[page] }}</span></button>
    <small>TAW {{ app.info?.version }} · {{ t("on this computer", "本机运行") }}</small>
  </nav>
</template>
