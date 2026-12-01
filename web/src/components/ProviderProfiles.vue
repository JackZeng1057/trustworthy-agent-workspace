<script setup lang="ts">
// 服务商档案 (design.md 5.13): every provider side by side, the one in use first. Add from a
// preset, edit, check with real calls, switch in one click (no restart), see recent use.
import { onMounted, ref } from "vue";
import { api, errorText, post, send } from "../api";
import { VIA, ago, type Listing, type Profile } from "../providers";
import ProfileEditor from "./ProfileEditor.vue";
import ProviderCard from "./ProviderCard.vue";

const emit = defineEmits<{ changed: [] }>();
const data = ref<Listing | null>(null);
const editor = ref<{ editing: string | null } | null>(null);
const checking = ref("");
const busy = ref(false);
const problem = ref("");
const note = ref("");
const saveName = ref("");

async function load() { data.value = await api<Listing>("/ui/config/providers"); }
onMounted(load);

async function act(run: () => Promise<Listing>, failed: string, done = "", changesModels = false) {
  problem.value = note.value = "";
  busy.value = true;
  try {
    data.value = await run();
    note.value = done;
    if (changesModels) emit("changed");
  } catch (error) {
    problem.value = `${failed}：${errorText(error)}`;
  } finally {
    busy.value = false;
  }
}

const path = (p: Profile | string) => `/ui/config/providers/${typeof p === "string" ? p : p.name}`;
const use = (p: Profile) => act(() => post<Listing>(`${path(p)}/use`), "没有切换", `已切换到 ${p.name}，新任务马上用它`, true);
const keep = (p: Profile) => act(() => send<Listing>("PUT", path(p)), "没有存回", `改动已存回 ${p.name}`);
const remove = (p: Profile) => act(() => send<Listing>("DELETE", path(p)), "没有删除", `已删除 ${p.name}`);
const saveCurrent = () => act(async () => {
  const listing = await send<Listing>("PUT", path(saveName.value.trim()));
  saveName.value = "";
  return listing;
}, "没有保存", "当前设置已存成档案");

async function check(p: Profile) {
  if (!window.confirm(`检测会真实调用 ${p.name} 的默认模型 ${p.default_model}，大约用 1 万输入 Token（按这家的价格计费）。继续？`)) return;
  checking.value = p.name;
  await act(() => post<Listing>(`${path(p)}/check`), "检测没有完成");
  checking.value = "";
}

function edited(listing: Listing) {
  const wasActive = editor.value?.editing === data.value?.active || listing.active !== data.value?.active;
  data.value = listing;
  editor.value = null;
  note.value = "已保存";
  if (wasActive) emit("changed");
}
defineExpose({ load });
</script>

<template>
  <section class="card providers">
    <h2>服务商档案
      <button type="button" class="primary" :disabled="busy" @click="editor = { editing: null }">+ 添加服务商</button></h2>
    <p class="muted-line">每套档案是一整组服务商设置（地址、密钥、模型）。点"切换到这里"立即生效，不用重启：新任务马上用它，已经在跑的任务继续用原来的。</p>

    <div v-if="data && !data.profiles.length" class="providers-empty">
      <p>还没有档案。可以从常用服务商里选一家添加，或者把下面"当前设置"直接存成第一份档案。</p>
      <form class="providers-save" @submit.prevent="saveCurrent">
        <input v-model="saveName" required maxlength="32" pattern="[a-z0-9][a-z0-9_\-]{0,31}" placeholder="档案名，如 deepseek" aria-label="档案名">
        <button type="submit" class="ghost" :disabled="busy">把当前设置存成档案</button></form>
    </div>

    <ul class="provider-list">
      <ProviderCard v-for="p in data?.profiles || []" :key="p.name" :profile="p" :active="data?.active === p.name"
                    :edited="!!data?.edited" :busy="busy" :checking="checking === p.name"
                    @use="use(p)" @check="check(p)" @edit="editor = { editing: p.name }" @remove="remove(p)"
                    @keep="keep(p)" @revert="use(p)" />
    </ul>
    <div v-if="data && data.profiles.length && !data.active" class="notice">现在用的设置不属于任何档案。
      <form class="providers-save inline" @submit.prevent="saveCurrent">
        <input v-model="saveName" required maxlength="32" pattern="[a-z0-9][a-z0-9_\-]{0,31}" placeholder="档案名" aria-label="档案名">
        <button type="submit" class="ghost" :disabled="busy">存成档案</button></form></div>
    <p class="problem error" role="alert">{{ problem }}</p>
    <p v-if="note" class="providers-ok" role="status">{{ note }}</p>

    <details v-if="data?.history.length" class="providers-history">
      <summary>最近切换（{{ data.history.length }}）</summary>
      <ol><li v-for="h in data.history" :key="h.at">
        <span>{{ ago(h.at) }}</span><span>{{ h.from || "手动设置" }} → <b>{{ h.to }}</b></span><small>{{ VIA[h.via] || h.via }}</small></li></ol>
    </details>
    <div class="notice calm">档案存在 ~/.taw/providers/，含密钥，只有你本人能读；页面和接口都拿不到任何密钥。
      用量是最近 {{ data?.usage_days ?? 30 }} 天经过各档案的模型调用，从本机任务记录统计。</div>

    <ProfileEditor v-if="editor" :editing="editor.editing" @done="edited" @close="editor = null" />
  </section>
</template>
