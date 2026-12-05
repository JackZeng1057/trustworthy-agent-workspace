<script setup lang="ts">
// Write a skill yourself; it takes effect at once.
import { computed, ref } from "vue";
import { errorText, post } from "../api";
import { t } from "../i18n";

const emit = defineEmits<{ saved: [] }>();
const f = ref({ name: "", title: "", about: "", how: "", words: "" });
const problem = ref("");
const hints = computed(() => ({
  name: t("Name (lowercase letters and hyphens, e.g. weekly-report)", "名字（英文小写和短横线，如 weekly-report）"),
  title: t("Title, e.g. Write the weekly report", "标题，如：写周报"),
  about: t("When to use it", "什么时候用"),
  how: t("How to do it (step by step)", "具体做法（一步一步写清楚）"),
  words: t("Keywords, separated by spaces (it comes along when the question has one)", "关键词，用空格隔开（问题里出现时会带上它）"),
}));

async function save() {
  problem.value = "";
  try {
    await post("/skills", { name: f.value.name.trim(), title: f.value.title.trim(), description: f.value.about.trim(),
      instructions: f.value.how.trim(), keywords: f.value.words.split(/\s+/).filter(Boolean) });
    f.value = { name: "", title: "", about: "", how: "", words: "" };
    emit("saved");
  } catch (error) {
    problem.value = t(`Not saved: ${errorText(error)}`, `没有保存：${errorText(error)}`);
  }
}
</script>

<template>
  <form class="memory-form" @submit.prevent="save">
    <input v-model="f.name" maxlength="48" pattern="[a-z0-9][a-z0-9\-]{1,47}"
           :placeholder="hints.name" :aria-label="hints.name">
    <input v-model="f.title" maxlength="80" :placeholder="hints.title" :aria-label="hints.title">
    <input v-model="f.about" maxlength="300" :placeholder="hints.about" :aria-label="hints.about">
    <textarea v-model="f.how" maxlength="2000" rows="4" :placeholder="hints.how" :aria-label="hints.how"></textarea>
    <input v-model="f.words" maxlength="300" :placeholder="hints.words" :aria-label="hints.words">
    <button type="submit" class="primary">{{ t("Save skill", "保存技能") }}</button>
    <p class="problem">{{ problem }}</p>
  </form>
</template>
