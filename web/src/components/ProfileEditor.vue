<script setup lang="ts">
// Add a provider profile from a preset, or edit one (design.md 5.13). The key is write-only:
// editing shows only whether one is stored; leaving the box empty keeps it, except when
// the address changes, where the server asks for it again so it never follows a new address.
import { computed, onMounted, ref } from "vue";
import { api, errorText, post, send } from "../api";
import { KIND, PROTOCOLS, isLocal, type Detail, type Listing, type Preset } from "../providers";
import KeyIdentify, { type Identified } from "./KeyIdentify.vue";

const props = defineProps<{ editing: string | null }>(); // null: a new profile
const emit = defineEmits<{ done: [listing: Listing]; close: [] }>();
const presets = ref<Preset[]>([]);
const picked = ref<Preset | null>(null);
const search = ref("");
const hadKey = ref(false);
const startUrl = ref("");
const f = ref({ name: "", protocol: "openai-compatible", base_url: "", api_key: "", models: "", default_model: "", context_limit: "" });
const switchNow = ref(true);
const busy = ref(false);
const problem = ref("");

onMounted(async () => {
  if (!props.editing) { presets.value = await api<Preset[]>("/ui/config/provider-presets"); return; }
  const d = await api<Detail>(`/ui/config/providers/${props.editing}`);
  f.value = { name: d.name, protocol: d.protocol, base_url: d.base_url, api_key: "", models: d.models.join(", "),
    default_model: d.default_model, context_limit: d.context_limit ? String(d.context_limit) : "" };
  hadKey.value = d.has_key;
  startUrl.value = d.base_url;
  picked.value = { id: "edit", label: d.name, kind: "official", protocol: d.protocol, base_url: d.base_url, models: d.models, key_page: "" };
});

const shown = computed(() => {
  const q = search.value.trim().toLowerCase();
  return presets.value.filter((p) => !q || `${p.label} ${p.base_url} ${p.id}`.toLowerCase().includes(q));
});
const models = computed(() => f.value.models.split(/[,，\s]+/).map((m) => m.trim()).filter(Boolean));
const local = computed(() => isLocal(f.value.protocol));
const moved = computed(() => !!props.editing && f.value.base_url.trim() !== startUrl.value);
const keyHint = computed(() => {
  if (local.value) return "本机服务不需要密钥";
  if (!props.editing || !hadKey.value) return "必填；只写不读，保存后页面再也拿不到它";
  return moved.value ? "换了地址，必须重新填密钥（原密钥不会发往新地址）" : "已保存一个密钥；留空表示不改";
});
const preview = computed(() => [
  ["协议", PROTOCOLS.find(([k]) => k === f.value.protocol)?.[1] || f.value.protocol],
  ["地址", f.value.base_url.trim() || "（用协议默认地址）"],
  ["密钥", f.value.api_key ? "已填写新密钥（保存后不再显示）" : hadKey.value && !moved.value ? "沿用已保存的" : local.value ? "不需要" : "未填"],
  ["模型", models.value.join("、") || "未填"],
  ["默认模型", f.value.default_model || models.value[0] || "未填"],
]);

function choose(p: Preset) {
  picked.value = p;
  f.value = { ...f.value, protocol: p.protocol, base_url: p.base_url, models: p.models.join(", "),
    default_model: p.models[0] || "", name: f.value.name || (p.id === "custom" ? "" : p.id) };
}

// From "识别": the preset it matched, its address, the models the key can call, the key.
function identified(r: Identified) {
  const p = presets.value.find((x) => x.id === r.preset);
  if (p) choose(p);
  const fallback = p?.models.find((m) => r.models.includes(m)) || r.models[0] || "";
  f.value = { ...f.value, base_url: r.base_url, protocol: r.protocol, api_key: r.key,
    models: fallback, default_model: fallback };
  found.value = r.models;
}
const found = ref<string[]>([]);

async function save() {
  problem.value = "";
  busy.value = true;
  const body = { base_url: f.value.base_url.trim(), protocol: f.value.protocol, api_key: f.value.api_key.trim() || null,
    models: models.value, default_model: f.value.default_model.trim() || models.value[0] || null,
    context_limit: f.value.context_limit ? Number(f.value.context_limit) : null };
  try {
    let listing = props.editing
      ? await send<Listing>("PATCH", `/ui/config/providers/${props.editing}`, body)
      : await post<Listing>("/ui/config/providers", { ...body, name: f.value.name.trim() });
    if (!props.editing && switchNow.value) listing = await post<Listing>(`/ui/config/providers/${f.value.name.trim()}/use`);
    emit("done", listing);
  } catch (error) {
    problem.value = `没有保存：${errorText(error)}`;
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <div class="overlay" @click.self="emit('close')" @keydown.esc="emit('close')">
    <section class="editor-box" role="dialog" aria-modal="true" :aria-label="editing ? '编辑档案' : '添加服务商'">
      <header><h2>{{ editing ? `编辑档案 ${editing}` : picked ? "填写服务商信息" : "添加服务商：先选一家" }}</h2>
        <button type="button" class="ghost" aria-label="关闭" @click="emit('close')">✕</button></header>

      <template v-if="!editing && !picked">
        <KeyIdentify @found="identified" />
        <input v-model="search" class="editor-search" placeholder="或者搜索名字或地址，如 deepseek、硅基、openrouter" aria-label="搜索预设">
        <ul class="preset-grid">
          <li v-for="p in shown" :key="p.id"><button type="button" @click="choose(p)">
            <b>{{ p.label }}</b><span :class="`badge ${KIND[p.kind].tone}`">{{ KIND[p.kind].label }}</span>
            <small>{{ p.base_url || (p.id === "custom" ? "自己填地址" : "本机默认地址") }}</small></button></li>
        </ul>
      </template>

      <form v-else class="editor-form" @submit.prevent="save">
        <button v-if="!editing" type="button" class="link" @click="picked = null">← 换一家</button>
        <label v-if="!editing" class="field edit"><span>档案名（小写字母、数字、- 和 _）</span>
          <input v-model="f.name" required maxlength="32" pattern="[a-z0-9][a-z0-9_\-]{0,31}" placeholder="例如 deepseek、relay-1"></label>
        <div class="editor-row">
          <label class="field edit"><span>协议</span>
            <select v-model="f.protocol"><option v-for="[k, label] in PROTOCOLS" :key="k" :value="k">{{ label }}</option></select></label>
          <label class="field edit grow"><span>地址（Base URL）</span>
            <input v-model="f.base_url" maxlength="500" :placeholder="local ? '留空用本机默认地址' : 'https://…/v1'"></label>
        </div>
        <label class="field edit"><span>API Key · {{ keyHint }}
          <a v-if="picked?.key_page" :href="picked.key_page" target="_blank" rel="noopener noreferrer">去申请 ↗</a></span>
          <input v-model="f.api_key" type="password" autocomplete="off" maxlength="500" :disabled="local"
                 :required="!local && (!editing || !hadKey || moved)" placeholder="sk-…"></label>
        <label class="field edit"><span>模型（逗号分隔，第一个是默认；本机服务可留空自动发现）</span>
          <input v-model="f.models" :required="!local" placeholder="例如 deepseek-flash, deepseek-v4-pro" list="key-models">
          <datalist id="key-models"><option v-for="m in found" :key="m" :value="m" /></datalist></label>
        <p v-if="found.length" class="field-note">这个密钥能用 {{ found.length }} 个模型，在"模型"框里输入可以搜索。</p>
        <div class="editor-row">
          <label class="field edit grow"><span>默认模型</span>
            <select v-model="f.default_model"><option value="">（用第一个）</option>
              <option v-for="m in models" :key="m" :value="m">{{ m }}</option></select></label>
          <label class="field edit"><span>上下文上限（Token，可不填）</span>
            <input v-model="f.context_limit" inputmode="numeric" pattern="[0-9]*" placeholder="128000"></label>
        </div>
        <p v-if="picked && !local && f.base_url && picked.kind === 'third_party'" class="notice">{{ KIND.third_party.note }}。</p>
        <div class="editor-preview"><b>保存后这份档案是：</b>
          <dl><div v-for="[k, v] in preview" :key="k"><dt>{{ k }}</dt><dd>{{ v }}</dd></div></dl></div>
        <label v-if="!editing" class="memory-toggle"><input v-model="switchNow" type="checkbox"> 保存后立即切换到它</label>
        <p class="problem error">{{ problem }}</p>
        <div class="editor-bar">
          <button type="button" class="ghost" @click="emit('close')">取消</button>
          <button type="submit" class="primary" :disabled="busy">{{ busy ? "保存中…" : "保存" }}</button></div>
      </form>
    </section>
  </div>
</template>
