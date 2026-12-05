<script setup lang="ts">
// A unified diff, one coloured span per line.
import { t } from "../i18n";
const props = defineProps<{ text: string; truncated?: boolean }>();
const kind = (line: string) =>
  line.startsWith("+++") || line.startsWith("---") || line.startsWith("@@") ? "meta"
    : line.startsWith("+") ? "add" : line.startsWith("-") ? "del" : "";
const lines = () => props.text.split("\n");
</script>

<template>
  <pre class="diff mono"><span v-for="(line, i) in lines()" :key="i" :class="kind(line)">{{ line + "\n" }}</span><span v-if="truncated" class="meta">{{ t("…… The change is too long; only the first part is shown", "…… 改动太长，只显示了前面一部分") }}
</span></pre>
</template>
