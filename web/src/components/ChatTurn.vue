<script setup lang="ts">
// One question and its reply: the execution trace, the answer (streamed while running),
// what waits for the person, checks, and the usage line.
import { computed, ref } from "vue";
import { errorText } from "../api";
import { percent, STATUS, tokens } from "../format";
import { app } from "../stores/app";
import { feedback, resume } from "../stores/chat";
import type { Item } from "../types";
import AppIcon from "./AppIcon.vue";
import ApprovalCards from "./ApprovalCards.vue";
import ExecutionTrace from "./ExecutionTrace.vue";
import MarkdownContent from "./MarkdownContent.vue";
import ProposalCards from "./ProposalCards.vue";

const props = defineProps<{ item: Item }>();
const verdict = ref("");

const proposed = (prefix: string) => props.item.steps.some((s) => s.text.startsWith(prefix));
// A provider out of credit handed the task to another profile: said under the answer too (9.64).
const switches = computed(() => props.item.steps.filter((s) => s.kind === "switched"));
const usage = computed(() => {
  const c = props.item.counters || {};
  if (!c.model_calls) return "";
  const steps = props.item.steps;
  const span = steps.length > 1 ? steps[steps.length - 1].at - steps[0].at : 0;
  const seconds = span > 0 ? ` · ${span.toFixed(1)} 秒` : "";
  return `${STATUS[props.item.status] || props.item.status} · 模型 ${c.model_calls} 次 · 工具 ${c.tool_calls} 次`
    + ` · 输入 ${tokens(c.input_tokens)} · 缓存命中 ${percent(c.cached_input_tokens, c.input_tokens)}${seconds}`;
});

async function judge(good: boolean) {
  try {
    await feedback(props.item.task_id!, good);
    verdict.value = good ? "已记为答得好" : "已记为答得不好";
  } catch (error) {
    verdict.value = `没记上：${errorText(error)}`;
  }
}

async function carryOn() {
  try {
    await resume(props.item);
  } catch (error) {
    app.busy = false;
    window.alert(`没能继续：${errorText(error)}`);
  }
}
</script>

<template>
  <article class="turn">
    <div class="ask">
      {{ item.question }}
      <div v-if="item.attachments?.length" class="ask-files">
        {{ item.attachments.map((a) => `${a.kind === "image" ? "🖼" : "📄"} ${a.name}`).join("  ") }}
      </div>
    </div>
    <div class="reply">
      <div class="avatar-bot"><AppIcon name="chat" :size="14" /></div>
      <div class="reply-body">
        <ExecutionTrace :item="item" />
        <div class="answer">
          <div v-if="item.status === 'running' && item.draft" class="draft">{{ item.draft }}</div>
          <MarkdownContent v-else-if="item.status === 'completed'" :text="item.answer || ''" bare />
          <ApprovalCards v-else-if="item.status === 'awaiting_approval' && item.task_id" :task-id="item.task_id"
                         @resumed="resume(item, false)" />
          <p v-else-if="item.status === 'interrupted'" class="problem">
            任务被中断了（比如服务重启）。进度已保存，可以从断点继续。</p>
          <p v-else-if="item.status !== 'running'" class="problem">{{ item.error || "失败了，没有给出原因。" }}</p>
          <p v-for="(s, i) in switches" :key="`sw${i}`" class="switch-line"
             title="原来的服务商余额或额度用完了，任务自动换到你存过的另一个服务商档案">{{ s.text }}</p>
          <p v-if="item.check && item.status !== 'running'" :class="`check-line ${item.check.kind}`"
             title="自动核对：输出条件逐字检查；引用的文件、行号、原文和本次是否读过">{{ item.check.text }}</p>
          <ProposalCards v-if="item.task_id && item.status !== 'running' && proposed('提议记住')"
                         kind="memory" :task-id="item.task_id" />
          <ProposalCards v-if="item.task_id && item.status !== 'running' && proposed('提议技能')"
                         kind="skills" :task-id="item.task_id" />
        </div>
        <div v-if="item.status !== 'running'" class="turn-foot">
          <button v-if="item.status === 'interrupted'" type="button" class="ghost warn" @click="carryOn">
            <AppIcon name="history" :size="13" />从断点继续</button>
          <button v-if="item.task_id" type="button" class="ghost" @click="app.inspecting = item.task_id">
            查看运行详情<AppIcon name="chevron" :size="13" /></button>
          <span v-if="item.status === 'completed' && item.task_id" class="verdict">
            <span v-if="verdict">{{ verdict }}</span>
            <template v-else>
              <button type="button" class="ghost" title="这个回答答得好（会影响以后自动选模型）"
                      @click="judge(true)">答得好</button>
              <button type="button" class="ghost" title="这个回答答得不好（会影响以后自动选模型）"
                      @click="judge(false)">不好</button>
            </template>
          </span>
          <span v-if="usage">{{ usage }}</span>
        </div>
      </div>
    </div>
  </article>
</template>
