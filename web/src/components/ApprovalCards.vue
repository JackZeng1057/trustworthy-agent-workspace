<script setup lang="ts">
// What a waiting task proposed (file changes, external tool calls): what each does, yes or no.
// Once nothing waits any more the task carries on (`resumed`).
import { onMounted, ref } from "vue";
import { api, errorText, HttpError, post } from "../api";
import { t } from "../i18n";
import { type Action, actionTitle, decideAction, statusOf } from "../stores/decisions";
import AppIcon from "./AppIcon.vue";
import DiffBlock from "./DiffBlock.vue";

const props = defineProps<{ taskId: string }>();
const emit = defineEmits<{ resumed: [] }>();
const cards = ref<{ action: Action; diff?: { diff: string; diff_truncated: boolean }; done?: string;
  problem?: string; busy?: boolean; loadError?: string }[]>([]);
const problem = ref("");

onMounted(async () => {
  try {
    const actions = await api<Action[]>(`/actions?task_id=${props.taskId}`);
    const waiting = actions.filter((a) => a.status === "proposed").reverse();
    if (!waiting.length) { // decided elsewhere (the terminal, another tab): just carry on
      await post(`/tasks/${props.taskId}/resume`).catch((error) => {
        if (!(error instanceof HttpError && error.status === 409)) throw error; // it already went on
      });
      emit("resumed");
      return;
    }
    cards.value = waiting.map((action) => ({ action }));
    for (const card of cards.value) {
      api(`/actions/${card.action.id}`).then((detail) => { card.diff = detail; },
        (error) => { card.loadError = t(`Cannot read the change: ${errorText(error)}`, `读不到改动：${errorText(error)}`); });
    }
  } catch (error) {
    problem.value = t(`Cannot read the changes awaiting approval: ${errorText(error)}`, `读不到待批准的修改：${errorText(error)}`);
  }
});

const shownInFull = (card: (typeof cards.value)[number]) => !!card.diff && !card.diff.diff_truncated;
// An external tool call (design.md 5.3) runs once when approved and cannot be undone.
const isCall = (card: (typeof cards.value)[number]) => card.action.operation === "call";

async function act(card: (typeof cards.value)[number], approve: boolean) {
  card.busy = true;
  card.problem = "";
  try {
    const result = await decideAction(card.action, approve);
    card.done = t(`${statusOf(result)[0]}: ${result.path}`, `${statusOf(result)[0]}：${result.path}`);
    if (result.task_resumed) emit("resumed");
  } catch (error) {
    card.busy = false;
    card.problem = t(`Did not work: ${errorText(error)}`, `没有成功：${errorText(error)}`);
  }
}
</script>

<template>
  <p v-if="problem" class="problem">{{ problem }}</p>
  <div class="approvals">
    <template v-for="card in cards" :key="card.action.id">
      <p v-if="card.done" class="decided">{{ card.done }}</p>
      <section v-else class="approval">
        <div class="approval-head">
          <AppIcon name="changes" :size="15" />
          <span class="what">{{ t(`Agent proposes: ${actionTitle(card.action)}`, `Agent 提议${actionTitle(card.action)}`) }}</span>
          <span :class="`badge ${statusOf(card.action)[1]}`">
            {{ statusOf(card.action)[0] }}</span>
        </div>
        <div class="approval-body">
          <DiffBlock v-if="card.diff" :text="card.diff.diff" :truncated="card.diff.diff_truncated" />
          <p v-else class="loading">{{ card.loadError || t("Reading the change…", "正在读取改动…") }}</p>
        </div>
        <div class="approval-actions">
          <!-- Only a change shown in full may be approved here; rejecting needs no diff. -->
          <button type="button" class="primary" :disabled="card.busy || !shownInFull(card)"
                  @click="act(card, true)">{{ isCall(card) ? t("Approve and run", "批准并执行") : t("Approve and write", "批准并写入") }}</button>
          <button type="button" class="ghost" :disabled="card.busy" @click="act(card, false)">{{ t("Reject", "拒绝") }}</button>
          <span v-if="card.diff?.diff_truncated" class="note">{{ isCall(card)
            ? t("The arguments are too long to show in full here, so they cannot be approved on the page: use taw action show / approve in the terminal.",
                "参数太长，网页显示不全，不能在这里批准：请在终端用 taw action show / approve 查看并批准。")
            : t("The change is too long to show in full here, so it cannot be approved on the page: use taw action show / approve in the terminal.",
                "改动太长，网页显示不全，不能在这里批准：请在终端用 taw action show / approve 查看并批准。") }}</span>
          <span v-else-if="isCall(card)" class="note">{{ t("Approving calls the external tool once with the arguments above; this cannot be undone.",
            "批准后会用上面这些参数调用一次外部工具；执行后不能撤销。") }}</span>
          <span v-else class="note">{{ t("Nothing is written until you approve; the file is read back after writing, and you can undo it later under File changes.",
            "批准后才会写入文件，写完会回读核对；之后可以在「文件操作」里撤销。") }}</span>
        </div>
        <p class="problem">{{ card.problem }}</p>
      </section>
    </template>
  </div>
</template>
