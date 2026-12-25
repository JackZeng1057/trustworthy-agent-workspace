<script setup lang="ts">
// One question and its reply: the execution trace, the answer (streamed while running),
// what waits for the person, checks, and the usage line.
import { computed, ref } from "vue";
import { errorText } from "../api";
import { percent, statusText, tokens, wasStopped } from "../format";
import { t } from "../i18n";
import { app } from "../stores/app";
import { feedback, resume } from "../stores/chat";
import type { IconName } from "../icons";
import type { Item } from "../types";
import AppIcon from "./AppIcon.vue";
import ApprovalCards from "./ApprovalCards.vue";
import ExecutionTrace from "./ExecutionTrace.vue";
import HelperLanes from "./HelperLanes.vue";
import HintLine from "./HintLine.vue";
import MarkdownContent from "./MarkdownContent.vue";
import ProposalCards from "./ProposalCards.vue";

const props = defineProps<{ item: Item; latest?: boolean }>();
const verdict = ref("");

// Step lines come from the server in its language at the time (design.md 9.74): match either.
const proposed = (...prefixes: string[]) =>
  props.item.steps.some((s) => prefixes.some((prefix) => s.text.startsWith(prefix)));
// A provider out of credit handed the task to another profile: said under the answer too (9.64).
const switches = computed(() => props.item.steps.filter((s) => s.kind === "switched"));
// An older question is not taken up again: later ones have moved on from what it left.
const continuable = computed(() => props.item.status === "interrupted" || (props.item.resumable && props.latest));
const found = computed((): { icon: IconName; tone: "" | "green" | "red" } => (props.item.check?.kind === "failed" ? { icon: "alert", tone: "red" }
  : props.item.check?.kind === "memory" ? { icon: "memory", tone: "" } : { icon: "check", tone: "green" }));
const stopped = computed(() => wasStopped(props.item.error));
const usage = computed(() => {
  const c = props.item.counters || {};
  if (!c.model_calls) return "";
  const steps = props.item.steps;
  const span = steps.length > 1 ? steps[steps.length - 1].at - steps[0].at : 0;
  const status = statusText(props.item.status, props.item.error);
  const given = tokens(c.input_tokens);
  const hit = percent(c.cached_input_tokens, c.input_tokens);
  const now = props.item.usage;
  const full = now ? t(` · context ${percent(now.context, now.limit)}`, ` · 上下文 ${percent(now.context, now.limit)}`) : "";
  const lent = c.helper_tokens ? t(` · helpers ${tokens(c.helper_tokens)}`, ` · 助手 ${tokens(c.helper_tokens)}`) : "";
  const seconds = span > 0 ? t(` · ${span.toFixed(1)} s`, ` · ${span.toFixed(1)} 秒`) : "";
  return t(
    `${status} · ${c.model_calls} model calls · ${c.tool_calls} tool calls · input ${given} · ${hit} cached${full}${lent}${seconds}`,
    `${status} · 模型 ${c.model_calls} 次 · 工具 ${c.tool_calls} 次 · 输入 ${given} · 缓存命中 ${hit}${full}${lent}${seconds}`,
  );
});

async function judge(good: boolean) {
  try {
    await feedback(props.item.task_id!, good);
    verdict.value = good ? t("Marked as a good answer", "已记为答得好") : t("Marked as a poor answer", "已记为答得不好");
  } catch (error) {
    verdict.value = t(`Not recorded: ${errorText(error)}`, `没记上：${errorText(error)}`);
  }
}

async function carryOn() {
  try {
    await resume(props.item);
  } catch (error) {
    app.busy = false;
    window.alert(t(`Could not continue: ${errorText(error)}`, `没能继续：${errorText(error)}`));
  }
}
</script>

<template>
  <article class="turn">
    <div class="ask">
      {{ item.question }}
      <div v-if="item.attachments?.length" class="ask-files">
        <span v-for="(a, i) in item.attachments" :key="i"><AppIcon :name="a.kind === 'image' ? 'image' : 'file'" :size="13" />{{ a.name }}</span>
      </div>
    </div>
    <div class="reply">
      <ExecutionTrace :item="item" />
      <HelperLanes v-if="item.helpers?.length" :item="item" />
      <div class="answer">
        <div v-if="item.status === 'running' && item.draft" class="draft"><MarkdownContent :text="item.draft" bare /></div>
        <MarkdownContent v-else-if="item.status === 'completed'" :text="item.answer || ''" bare />
        <ApprovalCards v-else-if="item.status === 'awaiting_approval' && item.task_id" :task-id="item.task_id"
                       @resumed="resume(item, false)" />
        <p v-else-if="item.status === 'interrupted'" class="problem">
          {{ t("The task was interrupted (for example, the service restarted). Progress is saved; you can continue from where it stopped.",
               "任务被中断了（比如服务重启）。进度已保存，可以从断点继续。") }}</p>
        <p v-else-if="stopped" class="stopped">{{ item.error }}</p>
        <p v-else-if="item.status !== 'running'" class="problem">{{ item.error || t("Failed, with no reason given.", "失败了，没有给出原因。") }}</p>
        <HintLine v-for="(s, i) in switches" :key="`sw${i}`" icon="alert" tone="orange"
           :title="t('The first provider ran out of credit, so the task moved to another provider profile you saved',
                     '原来的服务商余额或额度用完了，任务自动换到你存过的另一个服务商档案')">{{ s.text }}</HintLine>
        <HintLine v-if="item.check && item.status !== 'running'" v-bind="found"
           :title="t('Automatic checks: output rules checked word for word; cited files, line numbers, quoted text, and whether this task read them',
                     '自动核对：输出条件逐字检查；引用的文件、行号、原文和本次是否读过')">{{ item.check.text }}</HintLine>
        <ProposalCards v-if="item.task_id && item.status !== 'running' && proposed('提议记住', 'Propose remembering')"
                       kind="memory" :task-id="item.task_id" />
        <ProposalCards v-if="item.task_id && item.status !== 'running' && proposed('提议技能', 'Propose skill')"
                       kind="skills" :task-id="item.task_id" />
      </div>
      <div v-if="item.status !== 'running'" class="turn-foot">
        <button v-if="continuable" type="button" class="ghost" @click="carryOn">
          <AppIcon name="resume" :size="13" />{{ t("Continue", "从断点继续") }}</button>
        <span v-if="item.status === 'completed' && item.task_id" class="verdict">
          <span v-if="verdict">{{ verdict }}</span>
          <template v-else>
            <button type="button" class="icon-btn" :aria-label="t('Good', '答得好')"
                    :title="t('A good answer (affects which model is picked later)', '这个回答答得好（会影响以后自动选模型）')"
                    @click="judge(true)"><AppIcon name="up" :size="15" /></button>
            <button type="button" class="icon-btn" :aria-label="t('Poor', '不好')"
                    :title="t('A poor answer (affects which model is picked later)', '这个回答答得不好（会影响以后自动选模型）')"
                    @click="judge(false)"><AppIcon name="down" :size="15" /></button>
          </template>
        </span>
        <button v-if="item.task_id" type="button" class="bare" @click="app.inspecting = item.task_id">
          {{ t("Run details", "运行详情") }}<AppIcon name="chevron" :size="13" /></button>
        <span v-if="usage" class="usage-line">{{ usage }}</span>
      </div>
    </div>
  </article>
</template>
