<script setup lang="ts">
// How full the model's context is, and how much of the input its cache served.
import { computed } from "vue";
import { percent, tokens } from "../format";
import { t } from "../i18n";
import type { Usage } from "../types";

const NEARLY_FULL = 0.8;
const props = defineProps<{ usage: Usage }>();
const share = computed(() => (props.usage.limit ? Math.min(1, props.usage.context / props.usage.limit) : 0));
const size = computed(() => `${tokens(props.usage.context)} / ${tokens(props.usage.limit)}`);
const hit = computed(() => percent(props.usage.cached, props.usage.input));
</script>

<template>
  <span class="usage">
    <span :title="t(`What the last model call was given, against the most the model can take: ${size} tokens. Near the top, TAW folds old results away by itself`,
                    `最近一次发给模型的内容，占它一次最多能看多少：${size} Token。快满时 TAW 会自动收起旧的读取结果`)">
      {{ t("Context", "上下文") }}
      <span class="usage-bar" :class="{ high: share >= NEARLY_FULL }"><span :style="{ width: `${share * 100}%` }"></span></span>
      <b>{{ percent(usage.context, usage.limit) }}</b> <small>{{ size }}</small></span>
    <span :title="t('Of the last question\'s input, the part the provider had already cached; it costs much less', '最近一个问题的输入里，服务商之前存过、可以便宜算的比例。越高越省钱')">
      {{ t("Cache hit", "缓存命中") }} <b>{{ hit }}</b></span>
  </span>
</template>
