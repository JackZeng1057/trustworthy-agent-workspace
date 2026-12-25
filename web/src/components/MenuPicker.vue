<script setup lang="ts">
// A small button that opens a list of choices, each with a line saying what it does.
// (A native select can only show the names, and these choices need the second line.)
import { computed, nextTick, onUnmounted, ref } from "vue";
import { t } from "../i18n";
import type { IconName } from "../icons";
import AppIcon from "./AppIcon.vue";

export interface Choice { value: string; label: string; note?: string }
const props = defineProps<{ label: string; icon: IconName; choices: Choice[]; modelValue: string | null; end?: boolean;
  named?: boolean; about?: string }>();
const emit = defineEmits<{ "update:modelValue": [value: string] }>();
const open = ref(false);
const root = ref<HTMLElement | null>(null);
const current = computed(() => props.choices.find((c) => c.value === props.modelValue) || props.choices[0]);
const items = () => [...(root.value?.querySelectorAll<HTMLElement>("[role=menuitemradio]") || [])];

function outside(event: Event) {
  if (!root.value?.contains(event.target as Node)) close();
}
function show() {
  open.value = true;
  document.addEventListener("pointerdown", outside);
  nextTick(() => (items().find((el) => el.ariaChecked === "true") || items()[0])?.focus());
}
function close(refocus = false) {
  open.value = false;
  document.removeEventListener("pointerdown", outside);
  if (refocus) root.value?.querySelector("button")?.focus();
}
function pick(value: string) {
  emit("update:modelValue", value);
  close(true);
}
function move(event: KeyboardEvent) {
  const list = items();
  const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
  if (event.key === "Escape") { event.stopPropagation(); close(true); }
  if (event.key === "Tab") close();
  if (!step) return;
  event.preventDefault();
  const at = list.indexOf(document.activeElement as HTMLElement);
  list[(at + step + list.length) % list.length]?.focus();
}
onUnmounted(() => close());
</script>

<template>
  <div ref="root" class="picker" :class="{ open }">
    <button type="button" class="chip-btn" aria-haspopup="menu" :aria-expanded="open"
            :aria-label="`${label}: ${current?.label}`" :title="current?.note || label" @click="open ? close() : show()">
      <AppIcon :name="icon" :size="14" /><span>{{ named ? t(`${label}: ${current?.label}`, `${label}：${current?.label}`) : current?.label }}</span>
      <AppIcon name="chevron" :size="11" class="down" />
    </button>
    <div v-if="open" class="picker-menu" :class="{ end }" role="menu" :aria-label="label" @keydown="move">
      <p>{{ about || label }}</p>
      <button v-for="c in choices" :key="c.value" type="button" role="menuitemradio"
              :aria-checked="c.value === current?.value" @click="pick(c.value)">
        <span class="name">{{ c.label }}</span><small v-if="c.note">{{ c.note }}</small>
        <AppIcon v-if="c.value === current?.value" name="check" :size="14" />
      </button>
    </div>
  </div>
</template>
