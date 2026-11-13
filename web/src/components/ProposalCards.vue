<script setup lang="ts">
// Notes or skills an agent wants to keep: the exact text, where it came from, yes or no.
// Under an answer (`taskId`) or on the memory and skills pages (`proposals`).
import { onMounted, ref } from "vue";
import { api, errorText } from "../api";
import { decideProposal, KINDS, noteWhere, type Proposal } from "../stores/decisions";

const props = defineProps<{ kind: "memory" | "skills"; taskId?: string; proposals?: Proposal[] }>();
const emit = defineEmits<{ decided: [] }>();
const cards = ref<{ p: Proposal; done?: string; problem?: string; busy?: boolean }[]>([]);

onMounted(async () => {
  const list = props.proposals
    ?? (await api<Proposal[]>(`/${props.kind}/proposals?task_id=${props.taskId}&status=proposed`)).reverse();
  cards.value = list.map((p) => ({ p }));
});

const memory = props.kind === "memory";
const badge = (p: Proposal) => memory
  ? `想记住 · ${KINDS[p.kind || ""]} · ${noteWhere(p.scope, p.classification)}`
  : `想加技能 · ${p.name} · ${p.replaces ? `改成第 ${p.replaces + 1} 版` : "新技能"}`;

async function act(card: (typeof cards.value)[number], approve: boolean) {
  card.busy = true;
  card.problem = "";
  try {
    await decideProposal(props.kind, card.p, approve);
    card.done = memory ? `${approve ? "已记住" : "没有记"}：${card.p.content}`
      : `${approve ? "已采用" : "没有采用"}：${card.p.name}`;
    emit("decided");
  } catch (error) {
    card.busy = false;
    card.problem = `没有成功：${errorText(error)}`;
  }
}
</script>

<template>
  <div class="approvals">
    <template v-for="card in cards" :key="card.p.id">
      <p v-if="card.done" class="decided">{{ card.done }}</p>
      <section v-else class="memory-card">
        <div class="memory-head"><span class="badge orange">{{ badge(card.p) }}</span></div>
        <p v-if="memory" class="memory-text">{{ card.p.content }}</p>
        <template v-else>
          <p class="memory-text">{{ card.p.title }}：{{ card.p.description }}</p>
          <pre class="skill-text">{{ card.p.instructions }}</pre>
        </template>
        <div class="approval-actions">
          <button type="button" class="primary" :disabled="card.busy" @click="act(card, true)">
            {{ memory ? "记住" : "采用" }}</button>
          <button type="button" class="ghost" :disabled="card.busy" @click="act(card, false)">
            {{ memory ? "不记" : "不要" }}</button>
          <span v-if="memory" class="note">来源：{{ card.p.source }}。记住后，以后的任务会带上它；随时可以在「记忆」里忘掉。</span>
          <span v-else class="note">起因：{{ card.p.reason }}。采用后，合适的任务会带上它；随时可以在「技能」里撤销。</span>
        </div>
        <p class="problem">{{ card.problem }}</p>
      </section>
    </template>
  </div>
</template>
