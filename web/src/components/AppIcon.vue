<script setup lang="ts">
// One line icon. Small ones get a heavier stroke, so 13 px and 20 px look equally dark.
import { ICONS, type IconName } from "../icons";

withDefaults(defineProps<{ name: IconName; size?: number }>(), { size: 16 });
</script>

<template>
  <svg class="icon" :width="size" :height="size" viewBox="0 0 24 24" fill="none" stroke="currentColor"
       :stroke-width="size < 18 ? 2 : 1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <path :d="ICONS[name]" />
  </svg>
</template>
