<script setup lang="ts">
// The page's language (design.md 9.74): English or 简体中文, kept in this browser.
import { lang, LANG_NAMES, LANGS, setLang, t, type Lang } from "../i18n";

function choose(event: Event) {
  setLang((event.target as HTMLSelectElement).value as Lang);
}
</script>

<template>
  <label class="lang-switch" :title="t('Language', '界面语言')">
    <select :value="lang" :aria-label="t('Language', '界面语言')" @change="choose">
      <option v-for="code in LANGS" :key="code" :value="code">{{ LANG_NAMES[code] }}</option>
    </select>
  </label>
</template>
