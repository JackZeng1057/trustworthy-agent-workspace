<script setup lang="ts">
// The frame of every page but the conversation: title, one line about it, actions, content.
defineProps<{ title: string; lead?: string; wide?: boolean }>();
</script>

<template>
  <div class="page" :class="{ wide }">
    <header class="page-head">
      <div><h1>{{ title }}</h1><p v-if="lead">{{ lead }}</p></div>
      <slot name="actions" />
    </header>
    <slot />
  </div>
</template>
