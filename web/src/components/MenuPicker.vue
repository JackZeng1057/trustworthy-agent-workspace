<script setup lang="ts">
// A small button that opens a list of choices, each with a line saying what it does.
// (A native select can only show the names, and these choices need the second line.)
import { computed, nextTick, onUnmounted, ref } from "vue";
import { t } from "../i18n";
import type { IconName } from "../icons";
import AppIcon from "./AppIcon.vue";

export interface Choice { value: string; label: string; note?: string }
const props = defineProps<{ label: string; icon: IconName; choices: Choice[]; modelValue: string | null; end?: boolean;
  named?: boolean; about?: string; more?: string }>(); // more: a last line that leads elsewhere
const emit = defineEmits<{ "update:modelValue": [value: string]; more: [] }>();
const open = ref(false);
const root = ref<HTMLElement | null>(null);
const menu = ref<HTMLElement | null>(null);
const down = ref(false);
const current = computed(() => props.choices.find((c) => c.value === props.modelValue) || props.choices[0]);
const items = () => [...(root.value?.querySelectorAll<HTMLElement>("[role^=menuitem]") || [])];

function outside(event: Event) {
  if (!root.value?.contains(event.target as Node)) close();
}
// Upwards, over the text box; downwards where the page would cut it off and has more room below.
function place() {
  const el = menu.value;
  const anchor = el?.offsetParent?.getBoundingClientRect();
  const page = root.value?.closest(".view")?.getBoundingClientRect();
  if (!el || !anchor || !page) return;
  const above = anchor.top - page.top - 14;
  const below = Math.min(page.bottom, window.innerHeight) - anchor.bottom - 14;
  down.value = el.scrollHeight > above && below > above;
  const room = Math.max(120, down.value ? below : above);
  if (el.offsetHeight > room) el.style.maxHeight = `${room}px`;
}
function show() {
  open.value = true;
  down.value = false;
  document.addEventListener("pointerdown", outside);
  nextTick(() => {
    place();
    (items().find((el) => el.ariaChecked === "true") || items()[0])?.focus();
  });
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
    <div v-if="open" ref="menu" class="picker-menu" :class="{ end, below: down }" role="menu" :aria-label="label" @keydown="move">
      <p>{{ about || label }}</p>
      <button v-for="c in choices" :key="c.value" type="button" role="menuitemradio"
              :aria-checked="c.value === current?.value" @click="pick(c.value)">
        <span class="name">{{ c.label }}</span><small v-if="c.note">{{ c.note }}</small>
        <AppIcon v-if="c.value === current?.value" name="check" :size="14" />
      </button>
      <button v-if="more" type="button" role="menuitem" class="more" @click="close(); emit('more')">
        <span>{{ more }}</span><AppIcon name="chevron" :size="13" /></button>
    </div>
  </div>
</template>
