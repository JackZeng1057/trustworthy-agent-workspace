<script setup lang="ts">
// Write a skill yourself; it takes effect at once.
import { ref } from "vue";
import { errorText, post } from "../api";
import { t } from "../i18n";

const emit = defineEmits<{ saved: []; close: [] }>();
const f = ref({ name: "", title: "", about: "", how: "", words: "" });
const problem = ref("");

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
  <form class="group" @submit.prevent="save">
    <div class="form">
      <div class="form-row">
        <label class="field"><span>{{ t("Title", "标题") }}</span>
          <input v-model="f.title" maxlength="80" :placeholder="t('Write the weekly report', '写周报')"></label>
        <label class="field"><span>{{ t("Name", "名字") }}</span>
          <input v-model="f.name" maxlength="48" pattern="[a-z0-9][a-z0-9\-]{1,47}" placeholder="weekly-report">
          <small>{{ t("Lowercase letters, digits and hyphens", "英文小写、数字和短横线") }}</small></label>
      </div>
      <label class="field"><span>{{ t("When to use it", "什么时候用") }}</span>
        <input v-model="f.about" maxlength="300"></label>
      <label class="field"><span>{{ t("How to do it", "具体做法") }}</span>
        <textarea v-model="f.how" maxlength="2000" rows="5" :placeholder="t('Step by step', '一步一步写清楚')"></textarea></label>
      <label class="field"><span>{{ t("Keywords", "关键词") }}</span>
        <input v-model="f.words" maxlength="300">
        <small>{{ t("Separated by spaces. The skill comes along when a question has one.", "用空格隔开。问题里出现时会带上这个技能。") }}</small></label>
      <p class="problem">{{ problem }}</p>
      <div class="form-bar">
        <button type="submit" class="primary">{{ t("Save skill", "保存技能") }}</button>
        <button type="button" class="ghost" @click="emit('close')">{{ t("Cancel", "取消") }}</button></div>
    </div>
  </form>
</template>
