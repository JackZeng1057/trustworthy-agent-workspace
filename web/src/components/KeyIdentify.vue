<script setup lang="ts">
// "Only have a key?" (design.md 9.58): its shape says who may have made it; with the
// person's yes, the candidates' free model lists say which one it is and what it can call.
// A key whose prefix names its maker is checked with that maker alone, at once.
import { ref } from "vue";
import { errorText, post } from "../api";
import { t } from "../i18n";

export interface Identified { preset: string; base_url: string; protocol: string; models: string[]; key: string }
interface View { candidates: { id: string; label: string }[]; certain: boolean; addresses: string[];
  found: { preset: string; base_url: string; protocol: string; models: string[] } | null }

const emit = defineEmits<{ found: [result: Identified] }>();
const key = ref("");
const view = ref<View | null>(null);
const busy = ref(false);
const problem = ref("");

async function ask(check: boolean) {
  problem.value = "";
  busy.value = true;
  try {
    const got = await post<View>("/ui/config/provider-identify", { api_key: key.value.trim(), check });
    view.value = got;
    if (!got.candidates.length)
      problem.value = t("Cannot tell whose key this is; pick a provider below and fill it in by hand.", "认不出这个密钥是哪家的，请在下面选一家并手动填写。");
    else if (got.found) emit("found", { ...got.found, key: key.value.trim() });
    else if (check)
      problem.value = t("None of them accepted this key: it may be mistyped, expired, or from another provider.", "这几家都没认这个密钥：可能填错了、过期了，或属于别的服务商。");
    else if (got.certain && got.candidates.length === 1) await ask(true);
  } catch (error) {
    problem.value = t(`Not identified: ${errorText(error)}`, `没识别成：${errorText(error)}`);
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <div class="key-identify">
    <label class="field"><span>{{ t("Only have a key?", "只有密钥？") }}</span>
      <span class="key-row"><input v-model="key" type="password" autocomplete="off" maxlength="500" placeholder="sk-…">
        <button type="button" class="primary" :disabled="busy || key.trim().length < 8" @click="ask(false)">
          {{ busy ? t("Identifying…", "识别中…") : t("Identify", "识别") }}</button></span>
      <small>{{ t("Paste it to find out whose it is and which models it can call.", "粘贴进来，自动认出是哪家、能用哪些模型。") }}</small></label>
    <div v-if="view && view.candidates.length && !view.found && !(view.certain && view.candidates.length === 1)" class="key-ask">
      <p>{{ t(`By its format it may belong to: ${view.candidates.map((c) => c.label).join(", ")}.`,
        `按格式，它可能属于：${view.candidates.map((c) => c.label).join("、")}。`) }}</p>
      <p>{{ t("To confirm which, the key is sent to these official addresses (only the free model-list call, stopping at the first match):",
        "要确认是哪家，需要把密钥发到这些官方地址（只调用免费的模型列表接口，认出来就停）：") }}</p>
      <ul><li v-for="a in view.addresses" :key="a"><code>{{ a }}</code></li></ul>
      <button type="button" class="primary" :disabled="busy" @click="ask(true)">{{ t("Agree and check", "同意并核对") }}</button>
    </div>
    <p v-if="problem" class="problem">{{ problem }}</p>
  </div>
</template>
