<script setup lang="ts">
// One line worth knowing, said quietly: an icon in the state's colour, then plain text.
import type { IconName } from "../icons";
import AppIcon from "./AppIcon.vue";

withDefaults(defineProps<{ icon?: IconName; tone?: "" | "green" | "orange" | "red" }>(), { icon: "info", tone: "" });
</script>

<template>
  <p class="hint-line" :class="tone"><AppIcon :name="icon" :size="14" /><span><slot /></span></p>
</template>
