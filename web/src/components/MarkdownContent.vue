<script setup lang="ts">
// Answer text and .md previews through the safe Markdown subset (text nodes only).
// `bare`: no wrapper, for use inside an existing `.answer` block.
import { renderMarkdown } from "../markdown";

const props = defineProps<{ text: string; bare?: boolean }>();
const Rendered = () => renderMarkdown(props.text);
</script>

<template>
  <Rendered v-if="bare" />
  <div v-else class="answer"><Rendered /></div>
</template>
