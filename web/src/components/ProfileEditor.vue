<script setup lang="ts">
// Add a provider profile from a preset, or edit one (design.md 5.13). The key is write-only:
// editing shows only whether one is stored; leaving the box empty keeps it, except when
// the address changes, where the server asks for it again so it never follows a new address.
import { computed, onMounted, ref } from "vue";
import { api, errorText, post, send } from "../api";
import { t } from "../i18n";
import { KIND, isLocal, protocolName, protocols, type Detail, type Listing, type Preset } from "../providers";
import AppIcon from "./AppIcon.vue";
import HintLine from "./HintLine.vue";
import InfoRows from "./InfoRows.vue";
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
const preview = computed((): [string, string][] => {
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
  <Teleport to="body">
  <div class="overlay editor" @click.self="emit('close')" @keydown.esc="emit('close')">
    <section class="editor-box" role="dialog" aria-modal="true" :aria-label="editing ? t('Edit profile', '编辑档案') : t('Add provider', '添加服务商')">
      <header>
        <button v-if="!editing && picked" type="button" class="icon-btn" :title="t('Pick another', '换一家')" :aria-label="t('Pick another', '换一家')" @click="picked = null"><AppIcon name="back" /></button>
        <h2>{{ editing ? t(`Edit ${editing}`, `编辑 ${editing}`) : picked ? picked.label : t("Add a provider", "添加服务商") }}</h2>
        <button type="button" class="icon-btn" :title="t('Close', '关闭')" :aria-label="t('Close', '关闭')" @click="emit('close')"><AppIcon name="close" /></button></header>

      <div v-if="!editing && !picked" class="editor-body">
        <KeyIdentify @found="identified" />
        <input v-model="search" class="line-input" type="search" :placeholder="t('Or pick one: search by name or address', '或者直接选一家：搜索名字或地址')"
               :aria-label="t('Search presets', '搜索预设')">
        <ul class="preset-list">
          <li v-for="p in shown" :key="p.id"><button type="button" @click="choose(p)">
            <b>{{ p.label }}</b><small>{{ p.base_url.replace("https://", "") || (p.id === "custom" ? t("Enter the address yourself", "自己填地址") : t("Local default address", "本机默认地址")) }}</small>
            <span :class="`badge ${KIND[p.kind].tone}`">{{ KIND[p.kind].label }}</span></button></li>
        </ul>
      </div>

      <form v-else @submit.prevent="save">
        <div class="editor-body">
          <label v-if="!editing" class="field"><span>{{ t("Profile name", "档案名") }}</span>
            <input v-model="f.name" required maxlength="32" pattern="[a-z0-9][a-z0-9_\-]{0,31}" placeholder="deepseek">
            <small>{{ t("Lowercase letters, digits, - and _", "小写字母、数字、- 和 _") }}</small></label>
          <div class="form-row">
            <label class="field"><span>{{ t("Protocol", "协议") }}</span>
              <select v-model="f.protocol" class="select"><option v-for="[k, label] in protocols()" :key="k" :value="k">{{ label }}</option></select></label>
            <label class="field"><span>{{ t("Address (Base URL)", "地址（Base URL）") }}</span>
              <input v-model="f.base_url" maxlength="500" :placeholder="local ? t('Leave empty for the local default', '留空用本机默认地址') : 'https://…/v1'"></label>
          </div>
          <label class="field"><span>API Key</span>
            <input v-model="f.api_key" type="password" autocomplete="off" maxlength="500" :disabled="local"
                   :required="!local && (!editing || !hadKey || moved)" placeholder="sk-…">
            <small>{{ keyHint }} <a v-if="picked?.key_page" :href="picked.key_page" target="_blank" rel="noopener noreferrer">{{ t("Get one", "去申请") }}<AppIcon name="outward" :size="12" /></a></small></label>
          <label class="field"><span>{{ t("Models", "模型") }}</span>
            <input v-model="f.models" :required="!local" placeholder="deepseek-flash, deepseek-v4-pro" list="key-models">
            <datalist id="key-models"><option v-for="m in found" :key="m" :value="m" /></datalist>
            <small>{{ found.length ? t(`This key can call ${found.length} models; type here to search them.`, `这个密钥能用 ${found.length} 个模型，在这里输入可以搜索。`)
              : t("Comma-separated, the first is the default; leave empty for a local service to discover them.", "逗号分隔，第一个是默认；本机服务可留空自动发现。") }}</small></label>
          <div class="form-row">
            <label class="field"><span>{{ t("Context limit (tokens)", "上下文上限（Token）") }}</span>
              <input v-model="f.context_limit" inputmode="numeric" pattern="[0-9]*" :placeholder="t('Optional, e.g. 128000', '可不填，如 128000')"></label>
            <label class="field"><span>{{ t("Default model", "默认模型") }}</span>
              <select v-model="f.default_model" class="select"><option value="">{{ t("(the first one)", "（用第一个）") }}</option>
                <option v-for="m in models" :key="m" :value="m">{{ m }}</option></select></label>
          </div>
          <HintLine v-if="picked && !local && f.base_url && picked.kind === 'third_party'" icon="alert" tone="orange">{{ KIND.third_party.note }}{{ t(".", "。") }}</HintLine>
          <div class="field"><span>{{ t("What will be saved", "保存后是这样") }}</span><InfoRows class="preview-list" :rows="preview" /></div>
        </div>
        <div class="editor-bar">
          <label v-if="!editing" class="check"><input v-model="switchNow" type="checkbox"><span>{{ t("Switch to it after saving", "保存后立即切换到它") }}</span></label>
          <button type="button" class="ghost" @click="emit('close')">{{ t("Cancel", "取消") }}</button>
          <button type="submit" class="primary" :disabled="busy">{{ busy ? t("Saving…", "保存中…") : t("Save", "保存") }}</button>
          <p class="problem" role="alert">{{ problem }}</p></div>
      </form>
    </section>
  </div>
  </Teleport>
</template>
