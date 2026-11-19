<script setup lang="ts">
// The file changes a waiting task proposed: what each changes, the diff, yes or no.
// Once nothing waits any more the task carries on (`resumed`).
import { onMounted, ref } from "vue";
import { api, errorText, post } from "../api";
import { ACTION_STATUS, type Action, actionTitle, decideAction } from "../stores/decisions";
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
      await post(`/tasks/${props.taskId}/resume`);
      emit("resumed");
      return;
    }
    cards.value = waiting.map((action) => ({ action }));
    for (const card of cards.value) {
      api(`/actions/${card.action.id}`).then((detail) => { card.diff = detail; },
        (error) => { card.loadError = `读不到改动：${errorText(error)}`; });
    }
  } catch (error) {
    problem.value = `读不到待批准的修改：${errorText(error)}`;
  }
});

const shownInFull = (card: (typeof cards.value)[number]) => !!card.diff && !card.diff.diff_truncated;

async function act(card: (typeof cards.value)[number], approve: boolean) {
  card.busy = true;
  card.problem = "";
  try {
    const result = await decideAction(card.action, approve);
    card.done = `${ACTION_STATUS[result.status]?.[0] || result.status}：${result.path}`;
    if (result.task_resumed) emit("resumed");
  } catch (error) {
    card.busy = false;
    card.problem = `没有成功：${errorText(error)}`;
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
          <AppIcon name="file" :size="14" />
          <span class="what">Agent 提议{{ actionTitle(card.action) }}</span>
          <span :class="`badge ${ACTION_STATUS[card.action.status]?.[1] || ''}`">
            {{ ACTION_STATUS[card.action.status]?.[0] || card.action.status }}</span>
        </div>
        <div class="approval-body">
          <DiffBlock v-if="card.diff" :text="card.diff.diff" :truncated="card.diff.diff_truncated" />
          <template v-else>{{ card.loadError || "正在读取改动…" }}</template>
        </div>
        <div class="approval-actions">
          <!-- Only a change shown in full may be approved here; rejecting needs no diff. -->
          <button type="button" class="primary" :disabled="card.busy || !shownInFull(card)"
                  @click="act(card, true)">批准并写入</button>
          <button type="button" class="ghost" :disabled="card.busy" @click="act(card, false)">拒绝</button>
          <span v-if="card.diff?.diff_truncated" class="note">改动太长，网页显示不全，不能在这里批准：请在终端用 taw action show / approve 查看并批准。</span>
          <span v-else class="note">批准后才会写入文件，写完会回读核对；之后可以在「文件操作」里撤销。</span>
        </div>
        <p class="problem">{{ card.problem }}</p>
      </section>
    </template>
  </div>
</template>
