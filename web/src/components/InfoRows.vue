<script setup lang="ts">
// "label  value" rows; a value may be a badge: { badge: text, tone: "green" | "orange" }.
export type Value = string | { badge: string; tone: string };
defineProps<{ rows: [string, Value][] }>();
</script>

<template>
  <div class="rows">
    <div v-for="[k, v] in rows" :key="k">
      <span class="k">{{ k }}</span>
      <span v-if="typeof v === 'string'" class="v">{{ v }}</span>
      <span v-else :class="`badge ${v.tone} v`">{{ v.badge }}</span>
    </div>
  </div>
</template>
