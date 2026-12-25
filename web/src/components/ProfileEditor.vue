<script setup lang="ts">
// Add a provider profile from a preset, or edit one (design.md 5.13). The key is write-only:
// editing shows only whether one is stored; leaving the box empty keeps it, except when
// the address changes, where the server asks for it again so it never follows a new address.
import { computed, onMounted, ref } from "vue";
import { api, errorText, post, send } from "../api";
import { t } from "../i18n";
import { KIND, isLocal, protocolName, protocols, type Detail, type Listing, type Preset } from "../providers";
import AppIcon from "./AppIcon.vue";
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
  if (local.value) return t("A local service needs no key", "本机服务不需要密钥");
  if (!props.editing || !hadKey.value)
    return t("Required; write-only, the page can never read it back after saving", "必填；只写不读，保存后页面再也拿不到它");
  return moved.value ? t("The address changed, so enter the key again (the old key is never sent to a new address)",
    "换了地址，必须重新填密钥（原密钥不会发往新地址）") : t("A key is saved; leave empty to keep it", "已保存一个密钥；留空表示不改");
});
const preview = computed(() => {
  const empty = t("Not set", "未填");
  const key = f.value.api_key ? t("New key entered (not shown after saving)", "已填写新密钥（保存后不再显示）")
    : hadKey.value && !moved.value ? t("Keeps the saved one", "沿用已保存的") : local.value ? t("Not needed", "不需要") : empty;
  return [
    [t("Protocol", "协议"), protocolName(f.value.protocol)],
    [t("Address", "地址"), f.value.base_url.trim() || t("(the protocol's default address)", "（用协议默认地址）")],
    [t("Key", "密钥"), key],
    [t("Models", "模型"), models.value.join(t(", ", "、")) || empty],
    [t("Default model", "默认模型"), f.value.default_model || models.value[0] || empty],
  ];
});

function choose(p: Preset) {
  picked.value = p;
  f.value = { ...f.value, protocol: p.protocol, base_url: p.base_url, models: p.models.join(", "),
    default_model: p.models[0] || "", name: f.value.name || (p.id === "custom" ? "" : p.id) };
}

// From "Identify" (识别): the preset it matched, its address, the models the key can call, the key.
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
    problem.value = t(`Not saved: ${errorText(error)}`, `没有保存：${errorText(error)}`);
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <div class="overlay" @click.self="emit('close')" @keydown.esc="emit('close')">
    <section class="editor-box" role="dialog" aria-modal="true" :aria-label="editing ? t('Edit profile', '编辑档案') : t('Add provider', '添加服务商')">
      <header><h2>{{ editing ? t(`Edit profile ${editing}`, `编辑档案 ${editing}`) : picked ? t("Provider details", "填写服务商信息")
        : t("Add a provider: pick one first", "添加服务商：先选一家") }}</h2>
        <button type="button" class="icon-btn" :title="t('Close', '关闭')" :aria-label="t('Close', '关闭')" @click="emit('close')"><AppIcon name="close" /></button></header>

      <template v-if="!editing && !picked">
        <KeyIdentify @found="identified" />
        <input v-model="search" class="editor-search" :placeholder="t('Or search by name or address, e.g. deepseek, siliconflow, openrouter', '或者搜索名字或地址，如 deepseek、硅基、openrouter')"
               :aria-label="t('Search presets', '搜索预设')">
        <ul class="preset-grid">
          <li v-for="p in shown" :key="p.id"><button type="button" @click="choose(p)">
            <b>{{ p.label }}</b><span :class="`badge ${KIND[p.kind].tone}`">{{ KIND[p.kind].label }}</span>
            <small>{{ p.base_url || (p.id === "custom" ? t("Enter the address yourself", "自己填地址") : t("Local default address", "本机默认地址")) }}</small></button></li>
        </ul>
      </template>

      <form v-else class="editor-form" @submit.prevent="save">
        <button v-if="!editing" type="button" class="link" @click="picked = null"><AppIcon name="back" :size="13" />{{ t("Pick another", "换一家") }}</button>
        <label v-if="!editing" class="field edit"><span>{{ t("Profile name (lowercase letters, digits, - and _)", "档案名（小写字母、数字、- 和 _）") }}</span>
          <input v-model="f.name" required maxlength="32" pattern="[a-z0-9][a-z0-9_\-]{0,31}" :placeholder="t('e.g. deepseek, relay-1', '例如 deepseek、relay-1')"></label>
        <div class="editor-row">
          <label class="field edit"><span>{{ t("Protocol", "协议") }}</span>
            <select v-model="f.protocol"><option v-for="[k, label] in protocols()" :key="k" :value="k">{{ label }}</option></select></label>
          <label class="field edit grow"><span>{{ t("Address (Base URL)", "地址（Base URL）") }}</span>
            <input v-model="f.base_url" maxlength="500" :placeholder="local ? t('Leave empty for the local default', '留空用本机默认地址') : 'https://…/v1'"></label>
        </div>
        <label class="field edit"><span>API Key · {{ keyHint }}
          <a v-if="picked?.key_page" :href="picked.key_page" target="_blank" rel="noopener noreferrer">{{ t("Get one", "去申请") }}<AppIcon name="outward" :size="12" /></a></span>
          <input v-model="f.api_key" type="password" autocomplete="off" maxlength="500" :disabled="local"
                 :required="!local && (!editing || !hadKey || moved)" placeholder="sk-…"></label>
        <label class="field edit"><span>{{ t("Models (comma-separated, the first is the default; leave empty for a local service to discover them)",
          "模型（逗号分隔，第一个是默认；本机服务可留空自动发现）") }}</span>
          <input v-model="f.models" :required="!local" :placeholder="t('e.g. deepseek-flash, deepseek-v4-pro', '例如 deepseek-flash, deepseek-v4-pro')" list="key-models">
          <datalist id="key-models"><option v-for="m in found" :key="m" :value="m" /></datalist></label>
        <p v-if="found.length" class="field-note">{{ t(`This key can call ${found.length} models; type in the Models box to search them.`,
          `这个密钥能用 ${found.length} 个模型，在"模型"框里输入可以搜索。`) }}</p>
        <div class="editor-row">
          <label class="field edit grow"><span>{{ t("Default model", "默认模型") }}</span>
            <select v-model="f.default_model"><option value="">{{ t("(the first one)", "（用第一个）") }}</option>
              <option v-for="m in models" :key="m" :value="m">{{ m }}</option></select></label>
          <label class="field edit"><span>{{ t("Context limit (tokens, optional)", "上下文上限（Token，可不填）") }}</span>
            <input v-model="f.context_limit" inputmode="numeric" pattern="[0-9]*" placeholder="128000"></label>
        </div>
        <p v-if="picked && !local && f.base_url && picked.kind === 'third_party'" class="notice">{{ KIND.third_party.note }}{{ t(".", "。") }}</p>
        <div class="editor-preview"><b>{{ t("After saving, this profile is:", "保存后这份档案是：") }}</b>
          <dl><div v-for="[k, v] in preview" :key="k"><dt>{{ k }}</dt><dd>{{ v }}</dd></div></dl></div>
        <label v-if="!editing" class="memory-toggle"><input v-model="switchNow" type="checkbox"> {{ t("Switch to it after saving", "保存后立即切换到它") }}</label>
        <p class="problem error">{{ problem }}</p>
        <div class="editor-bar">
          <button type="button" class="ghost" @click="emit('close')">{{ t("Cancel", "取消") }}</button>
          <button type="submit" class="primary" :disabled="busy">{{ busy ? t("Saving…", "保存中…") : t("Save", "保存") }}</button></div>
      </form>
    </section>
  </div>
</template>
