<script setup lang="ts">
// Helpers for the next question: off, the model decides, or always (design.md 5.27).
import { computed } from "vue";
import { t } from "../i18n";
import { app, chooseHelpers, helpersChoice, type Helpers } from "../stores/app";
import MenuPicker, { type Choice } from "./MenuPicker.vue";

const choices = computed((): Choice[] => [
  { value: "auto", label: t("Auto", "自动"), note: t("The model sends helpers when a question has several parts worth it", "问题有好几块、值得分开看时，由模型决定派助手") },
  { value: "on", label: t("On", "开"), note: t("Always split it among up to 3 helpers. More thorough, uses more tokens", "一定分给最多 3 个助手：看得更细，Token 也用得更多") },
  { value: "off", label: t("Off", "关"), note: t("One agent does all of it. Fastest and cheapest", "一个 Agent 自己做完，最快也最省") },
]);
</script>

<template>
  <MenuPicker v-if="app.info?.helpers" class="brief" icon="team" named :label="t('Helpers', '助手')" :choices="choices"
              :about="t('Extra read-only agents: each looks into one part of a big question, then the main one writes the answer', '助手就是子 Agent：每个只读文件、看问题的一块，最后由主 Agent 汇总成答案')"
              :model-value="helpersChoice()" @update:model-value="chooseHelpers($event as Helpers)" />
</template>
