<script setup lang="ts">
// A titled part of a page, with room for its own actions on the right.
defineProps<{ title: string; note?: string }>();
</script>

<template>
  <section class="sect">
    <header class="sect-head">
      <div><h2>{{ title }}</h2><p v-if="note">{{ note }}</p></div>
      <slot name="actions" />
    </header>
    <slot />
  </section>
</template>
