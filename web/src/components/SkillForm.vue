<script setup lang="ts">
// Write a skill yourself; it takes effect at once.
import { ref } from "vue";
import { errorText, post } from "../api";

const emit = defineEmits<{ saved: [] }>();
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
    problem.value = `没有保存：${errorText(error)}`;
  }
}
</script>

<template>
  <form class="memory-form" @submit.prevent="save">
    <input v-model="f.name" maxlength="48" pattern="[a-z0-9][a-z0-9\-]{1,47}"
           placeholder="名字（英文小写和短横线，如 weekly-report）" aria-label="名字（英文小写和短横线，如 weekly-report）">
    <input v-model="f.title" maxlength="80" placeholder="标题，如：写周报" aria-label="标题，如：写周报">
    <input v-model="f.about" maxlength="300" placeholder="什么时候用" aria-label="什么时候用">
    <textarea v-model="f.how" maxlength="2000" rows="4" placeholder="具体做法（一步一步写清楚）" aria-label="具体做法（一步一步写清楚）"></textarea>
    <input v-model="f.words" maxlength="300" placeholder="关键词，用空格隔开（问题里出现时会带上它）" aria-label="关键词，用空格隔开（问题里出现时会带上它）">
    <button type="submit" class="primary">保存技能</button>
    <p class="problem">{{ problem }}</p>
  </form>
</template>
