<script setup lang="ts">
// One provider profile (design.md 5.13): who sees the requests, whether it last passed its
// check, what went through it lately, and the actions. The one in use is marked and first.
import { computed, ref } from "vue";
import { KIND, VERDICT, ago, protocolName, usageLine, type Profile } from "../providers";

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
  <li :class="['provider-card', { active }]">
    <div class="pc-head">
      <div class="pc-title">
        <b>{{ profile.name }}</b>
        <span :class="`badge ${kind.tone}`" :title="kind.note">{{ kind.label }}</span>
        <span v-if="active" :class="`badge ${edited ? 'orange' : 'green'}`">{{ edited ? "正在用 · 当前设置改过" : "正在用" }}</span>
      </div>
      <div class="pc-actions">
        <button v-if="!active" type="button" class="primary" :disabled="busy" @click="emit('use')">切换到这里</button>
        <button type="button" class="ghost" :disabled="busy || checking" title="真实调用默认模型，约 1 万输入 Token"
                @click="emit('check')">{{ checking ? "检测中…" : "检测" }}</button>
        <button type="button" class="ghost" :disabled="busy" @click="emit('edit')">编辑</button>
        <div class="pc-more">
          <button type="button" class="ghost" aria-label="更多操作" :aria-expanded="menu" @click="menu = !menu; armed = false">⋯</button>
          <div v-if="menu" class="pc-menu" role="menu">
            <button type="button" role="menuitem" class="danger" :disabled="busy || active"
                    :title="active ? '正在用的档案不能删，先切换到别的' : ''" @click="remove">
              {{ armed ? "再点一次确认删除" : "删除档案" }}</button>
          </div>
        </div>
      </div>
    </div>

    <dl class="pc-facts">
      <div><dt>地址</dt><dd>{{ profile.host }}</dd></div>
      <div><dt>协议</dt><dd>{{ protocolName(profile.protocol) }}</dd></div>
      <div><dt>默认模型</dt><dd>{{ profile.default_model || "—" }}<small v-if="profile.models.length > 1"> 等 {{ profile.models.length }} 个</small></dd></div>
      <div><dt>密钥</dt><dd :class="{ warn: !profile.has_key && profile.kind !== 'local' }">
        {{ profile.has_key ? "已保存" : profile.kind === "local" ? "不需要" : "没有" }}</dd></div>
    </dl>
    <p v-if="profile.kind === 'third_party'" class="pc-note">{{ kind.note }}</p>

    <div class="pc-status">
      <button v-if="verdict && profile.check" type="button" :class="`pc-verdict ${verdict.tone}`" :aria-expanded="open" @click="open = !open">
        {{ verdict.mark }} {{ verdict.label }} · {{ ago(profile.check.at) }} · {{ profile.check.model }} {{ open ? "▴" : "▾" }}</button>
      <span v-else class="pc-verdict">未检测过：点"检测"确认 Key、模型和工具调用都能用</span>
      <span class="pc-usage">{{ usageLine(profile.usage) }}</span>
    </div>
    <ul v-if="open && profile.check" class="pc-checks">
      <li v-for="c in profile.check.checks" :key="c.name" :class="VERDICT[c.verdict]?.tone">
        <span class="mark">{{ VERDICT[c.verdict]?.mark }}</span><b>{{ c.name }}</b><span>{{ c.detail }}</span></li>
      <li class="muted">本次检测用了 {{ profile.check.input_tokens.toLocaleString() }} 输入 Token</li>
    </ul>
    <p v-if="failedLately" class="pc-failure">最近一次调用失败（{{ ago(failedLately.last_failure) }}）：{{ failedLately.last_error }}</p>

    <div v-if="active && edited" class="pc-edited">
      <span>"当前设置"在下面被改过，和这份档案不一致了。</span>
      <button type="button" class="ghost" :disabled="busy" @click="emit('keep')">把改动存回档案</button>
      <button type="button" class="ghost" :disabled="busy" @click="emit('revert')">放弃改动，按档案重来</button>
    </div>
  </li>
</template>
