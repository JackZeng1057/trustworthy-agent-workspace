<script setup lang="ts">
// The access-token box, shown when taw-api answers 401.
import { nextTick, ref, watch } from "vue";
import { gate, unlock } from "../api";

const emit = defineEmits<{ unlocked: [] }>();
const value = ref("");
const input = ref<HTMLInputElement | null>(null);
watch(() => gate.open, (open) => { if (open) nextTick(() => input.value?.focus()); }, { immediate: true });

function submit() {
  unlock(value.value);
  emit("unlocked");
}
</script>

<template>
  <div v-if="gate.open" class="overlay">
    <form class="gate-box" @submit.prevent="submit">
      <p>这个服务需要访问口令（启动时设置的 <code>TAW_API_TOKEN</code>）。</p>
      <input ref="input" v-model="value" type="password" autocomplete="off" placeholder="访问口令">
      <button type="submit" class="primary">进入</button>
      <p class="error">{{ gate.message }}</p>
    </form>
  </div>
</template>
