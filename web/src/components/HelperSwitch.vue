<script setup lang="ts">
// Helpers for the next question: off, the model decides, or always (design.md 5.27).
import { computed } from "vue";
import { t } from "../i18n";
import { app, chooseHelpers, helpersChoice, type Helpers } from "../stores/app";
import AppIcon from "./AppIcon.vue";

const choices = computed((): [Helpers, string, string][] => [
  ["off", t("Off", "关"), t("One agent does all of it. Fastest and cheapest", "一个 Agent 自己做完，最快也最省")],
  ["auto", t("Auto", "自动"), t("The model sends helpers when a question has several parts worth it", "问题有好几块、值得分开看时，由模型决定派助手")],
  ["on", t("On", "开"), t("Always split it among up to 3 helpers. More thorough, uses more tokens", "一定分给最多 3 个助手：看得更细，Token 也用得更多")],
]);
const value = computed(helpersChoice);
</script>

<template>
  <fieldset v-if="app.info?.helpers" class="helper-switch">
    <legend :title="t('Helpers are extra read-only agents: each looks into one part of a big question, then the main one writes the answer', '助手就是子 Agent：大问题拆成几块，每个助手只读文件、看一块，最后由主 Agent 汇总成答案')"><AppIcon name="team" :size="15" />{{ t("Helpers", "助手") }}</legend>
    <label v-for="[key, name, note] in choices" :key="key" :class="{ chosen: value === key, always: key === 'on' }" :title="note">
      <input type="radio" name="helpers" :value="key" :checked="value === key" @change="chooseHelpers(key)">{{ name }}
    </label>
  </fieldset>
</template>
