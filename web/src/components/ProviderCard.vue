<script setup lang="ts">
// One provider profile (design.md 5.13): who sees the requests, whether it last passed its
// check, what went through it lately, and the actions. The one in use is marked and first.
import { computed, ref } from "vue";
import { KIND, VERDICT, ago, protocolName, usageLine, type Profile } from "../providers";
import { t } from "../i18n";
import AppIcon from "./AppIcon.vue";
import HintLine from "./HintLine.vue";

const props = defineProps<{ profile: Profile; active: boolean; edited: boolean; busy: boolean; checking: boolean }>();
const emit = defineEmits<{ use: []; check: []; edit: []; remove: []; keep: []; revert: [] }>();
const open = ref(false); // the check's details
const armed = ref(false); // delete waits for a second click
const menu = ref(false);
const kind = computed(() => KIND[props.profile.kind]);
const verdict = computed(() => (props.profile.check ? VERDICT[props.profile.check.verdict] : null));
const failedLately = computed(() => {
  const u = props.profile.usage;
  return u?.last_failure && (!u.last_ok || u.last_failure > u.last_ok) ? u : null;
});

function remove() {
  if (!armed.value) { armed.value = true; return; }
  armed.value = false;
  menu.value = false;
  emit("remove");
}
</script>

<template>
  <li class="row">
    <div class="row-main">
      <div class="what pc-title">
        <b>{{ profile.name }}</b>
        <span :class="`badge ${kind.tone}`" :title="kind.note">{{ kind.label }}</span>
        <span v-if="active" :class="`badge ${edited ? 'orange' : 'green'}`">{{ edited ? t("In use · current settings changed", "正在用 · 当前设置改过") : t("In use", "正在用") }}</span>
      </div>
      <div class="acts">
        <button v-if="!active" type="button" class="ghost" :disabled="busy" @click="emit('use')">{{ t("Use this", "切换到这里") }}</button>
        <button type="button" class="bare" :disabled="busy || checking"
                :title="t('Makes real calls to the default model, about 10,000 input tokens', '真实调用默认模型，约 1 万输入 Token')"
                @click="emit('check')">{{ checking ? t("Checking…", "检测中…") : t("Check", "检测") }}</button>
        <button type="button" class="bare" :disabled="busy" @click="emit('edit')">{{ t("Edit", "编辑") }}</button>
        <div class="pc-more">
          <button type="button" class="icon-btn" :title="t('More', '更多操作')" :aria-label="t('More', '更多操作')" :aria-expanded="menu" @click="menu = !menu; armed = false"><AppIcon name="more" /></button>
          <div v-if="menu" class="menu" role="menu">
            <button type="button" role="menuitem" class="danger" :disabled="busy || active"
                    :title="active ? t('The profile in use cannot be deleted; switch to another first', '正在用的档案不能删，先切换到别的') : ''" @click="remove">
              {{ armed ? t("Click again to delete", "再点一次确认删除") : t("Delete profile", "删除档案") }}</button>
          </div>
        </div>
      </div>
    </div>

    <dl class="pc-facts">
      <div><dt>{{ t("Address", "地址") }}</dt><dd>{{ profile.host }}</dd></div>
      <div><dt>{{ t("Protocol", "协议") }}</dt><dd>{{ protocolName(profile.protocol) }}</dd></div>
      <div><dt>{{ t("Default model", "默认模型") }}</dt><dd>{{ profile.default_model || "—" }}<small v-if="profile.models.length > 1">
        {{ t(`(${profile.models.length} in all)`, `等 ${profile.models.length} 个`) }}</small></dd></div>
      <div><dt>{{ t("Key", "密钥") }}</dt><dd :class="{ warn: !profile.has_key && profile.kind !== 'local' }">
        {{ profile.has_key ? t("Saved", "已保存") : profile.kind === "local" ? t("Not needed", "不需要") : t("None", "没有") }}</dd></div>
    </dl>
    <HintLine v-if="profile.kind === 'third_party'" icon="alert" tone="orange">{{ kind.note }}</HintLine>
    <div class="pc-status">
      <button v-if="verdict && profile.check" type="button" :class="`pc-verdict ${verdict.tone}`" :aria-expanded="open" @click="open = !open">
        <AppIcon :name="verdict.icon" :size="12" />{{ verdict.label }} · {{ ago(profile.check.at) }} · {{ profile.check.model }}<AppIcon name="chevron" :size="12" class="turn-down" /></button>
      <span v-else class="pc-verdict">{{ t("Not checked yet: use Check to confirm the key, the model and tool calls all work",
        "未检测过：点\"检测\"确认 Key、模型和工具调用都能用") }}</span>
      <span class="pc-usage">{{ usageLine(profile.usage) }}</span>
    </div>
    <ul v-if="open && profile.check" class="pc-checks">
      <li v-for="c in profile.check.checks" :key="c.name" :class="VERDICT[c.verdict]?.tone">
        <span class="mark"><AppIcon :name="(VERDICT[c.verdict] || VERDICT.note).icon" :size="13" /></span><b>{{ c.name }}</b><span>{{ c.detail }}</span></li>
      <li class="muted">{{ t(`This check used ${profile.check.input_tokens.toLocaleString()} input tokens`,
        `本次检测用了 ${profile.check.input_tokens.toLocaleString()} 输入 Token`) }}</li>
    </ul>
    <p v-if="failedLately" class="problem">{{ t(`The last call failed (${ago(failedLately.last_failure)}): `,
      `最近一次调用失败（${ago(failedLately.last_failure)}）：`) }}{{ failedLately.last_error }}</p>

    <div v-if="active && edited" class="pc-edited">
      <HintLine icon="alert" tone="orange">{{ t("The current settings below were changed and no longer match this profile.", "下面的当前设置改过，和这份档案不一致了。") }}</HintLine>
      <button type="button" class="ghost" :disabled="busy" @click="emit('keep')">{{ t("Save changes to the profile", "把改动存回档案") }}</button>
      <button type="button" class="ghost" :disabled="busy" @click="emit('revert')">{{ t("Discard changes, use the profile", "放弃改动，按档案重来") }}</button>
    </div>
  </li>
</template>
