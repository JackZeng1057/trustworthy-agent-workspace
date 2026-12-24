<script setup lang="ts">
// Line icons drawn from one path each (the same set the old page used).
const PATHS: Record<string, string> = {
  more: "M5 12h.01M12 12h.01M19 12h.01",
  plus: "M12 5v14M5 12h14",
  close: "m6 6 12 12M18 6 6 18",
  search: "M21 21l-5-5M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0",
  sidebar: "M4 4h16v16H4zM9 4v16",
  panel: "M4 4h16v16H4zM15 4v16",
  compose: "M12 4H5v15h15v-7M14 5l5 5M10 14l1-5 7-7 4 4-7 7z",
  chat: "M4 4h16v12H9l-5 4z",
  folder: "M3 6h6l2 2h10v12H3z",
  chevron: "m9 5 7 7-7 7",
  refresh: "M20 5v6h-6M20 11a8 8 0 1 0-2.3 6",
  shield: "m12 3-7 3v5c0 4 3 8 7 10 4-2 7-6 7-10V6zM9 12l2 2 4-4",
  settings: "M4 7h16M4 17h16M8 4v6M16 14v6",
  tools: "m14 6 4 4M4 20l5-1L20 8l-4-4L5 15z",
  plug: "M8 3v5m8-5v5M5 8h14v3a7 7 0 0 1-14 0zM12 18v4",
  file: "M6 3h8l4 4v14H6zM14 3v5h5M9 12h6m-6 4h6",
  code: "m8 7-5 5 5 5m8-10 5 5-5 5m-3-13-2 16",
  arrow: "M12 19V5m-6 6 6-6 6 6",
  check: "m5 12 4 4L19 6",
  monitor: "M3 4h18v13H3zM12 17v4m-4 0h8",
  spark: "m12 3 2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5z",
  history: "M3 4v6h6M3 10a9 9 0 1 1 2 8M12 7v6l4 2",
  alert: "M12 8v5M12 16h.01M10.3 4 2.5 18a2 2 0 0 0 1.7 3h15.6a2 2 0 0 0 1.7-3L13.7 4a2 2 0 0 0-3.4 0z",
  team: "M12.5 7.5a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0M2.5 20v-1a5 5 0 0 1 5-5h3a5 5 0 0 1 5 5v1M15.5 4.3a3.5 3.5 0 0 1 0 6.4M18 14.5a5 5 0 0 1 3.5 4.7v.8",
  brand: "M5.5 6.5h13M12 6.5V18", // the T of TAW, drawn heavier in the sidebar
  stop: "M7 7h10v10H7z",
  sliders: "M4 8h9m5 0h2M4 16h2m5 0h9M15.5 5.5v5M8.5 13.5v5",
  bulb: "M9 18h6M10 21h4M8 14a6 6 0 1 1 8 0c-.8.7-1 1.2-1 2H9c0-.8-.2-1.3-1-2",
  fold: "M4 6h16M4 12h10M4 18h7",
  clip: "m21 11-8.5 8.5a5 5 0 0 1-7-7L14 4a3.5 3.5 0 0 1 5 5l-8.5 8.5a2 2 0 0 1-3-3L15 7",
};
withDefaults(defineProps<{ name: string; size?: number }>(), { size: 16 });
</script>

<template>
  <svg class="icon" :width="size" :height="size" viewBox="0 0 24 24" fill="none" stroke="currentColor"
       stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <path :d="PATHS[name] || PATHS.file" />
  </svg>
</template>
