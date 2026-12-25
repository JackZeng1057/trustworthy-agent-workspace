<script setup lang="ts">
// "label  value" rows; a value may be a state: { badge: text, tone: "green" | "orange" }.
export type Value = string | { badge: string; tone: string };
defineProps<{ rows: [string, Value][] }>();
</script>

<template>
  <dl class="group specs">
    <div v-for="[k, v] in rows" :key="k">
      <dt>{{ k }}</dt>
      <dd v-if="typeof v === 'string'">{{ v }}</dd>
      <dd v-else><span :class="`badge ${v.tone}`">{{ v.badge }}</span></dd>
    </div>
  </dl>
</template>
