<script setup lang="ts">
// The frame every management page shares: eyebrow, title, lead, then its content.
defineProps<{ eyebrow: string; title: string; lead?: string }>();
</script>

<template>
  <div class="page">
    <div class="eyebrow">{{ eyebrow }}</div>
    <h1>{{ title }}</h1>
    <p v-if="lead" class="lead">{{ lead }}</p>
    <slot />
  </div>
</template>
