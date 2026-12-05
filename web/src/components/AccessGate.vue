<script setup lang="ts">
// The access-token box, shown when taw-api answers 401.
import { nextTick, ref, watch } from "vue";
import { gate, unlock } from "../api";
import { t } from "../i18n";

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
      <p>{{ t("This service needs an access token (the", "这个服务需要访问口令（启动时设置的") }}
        <code>TAW_API_TOKEN</code>{{ t(" set when it started).", "）。") }}</p>
      <input ref="input" v-model="value" type="password" autocomplete="off" :placeholder="t('Access token', '访问口令')">
      <button type="submit" class="primary">{{ t("Enter", "进入") }}</button>
      <p class="error">{{ gate.message }}</p>
    </form>
  </div>
</template>
