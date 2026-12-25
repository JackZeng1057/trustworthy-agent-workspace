<script setup lang="ts">
// Notes or skills an agent wants to keep: the exact text, where it came from, yes or no.
// Under an answer (`taskId`) or on the memory and skills pages (`proposals`).
import { onMounted, ref } from "vue";
import { api, errorText } from "../api";
import { t } from "../i18n";
import { decideProposal, KINDS, noteWhere, type Proposal } from "../stores/decisions";
import AppIcon from "./AppIcon.vue";

const props = defineProps<{ kind: "memory" | "skills"; taskId?: string; proposals?: Proposal[] }>();
const emit = defineEmits<{ decided: [] }>();
const cards = ref<{ p: Proposal; done?: string; problem?: string; busy?: boolean }[]>([]);

onMounted(async () => {
  const list = props.proposals
    ?? (await api<Proposal[]>(`/${props.kind}/proposals?task_id=${props.taskId}&status=proposed`)).reverse();
  cards.value = list.map((p) => ({ p }));
});

const memory = props.kind === "memory";
function badge(p: Proposal): string {
  if (memory) {
    const what = `${KINDS[p.kind || ""]} · ${noteWhere(p.scope, p.classification)}`;
    return t(`Wants to remember · ${what}`, `想记住 · ${what}`);
  }
  const version = p.replaces
    ? t(`becomes version ${p.replaces + 1}`, `改成第 ${p.replaces + 1} 版`) : t("new skill", "新技能");
  return t(`Wants to add a skill · ${p.name} · ${version}`, `想加技能 · ${p.name} · ${version}`);
}

async function act(card: (typeof cards.value)[number], approve: boolean) {
  card.busy = true;
  card.problem = "";
  try {
    await decideProposal(props.kind, card.p, approve);
    card.done = memory
      ? (approve ? t(`Remembered: ${card.p.content}`, `已记住：${card.p.content}`)
        : t(`Not remembered: ${card.p.content}`, `没有记：${card.p.content}`))
      : (approve ? t(`Adopted: ${card.p.name}`, `已采用：${card.p.name}`)
        : t(`Not adopted: ${card.p.name}`, `没有采用：${card.p.name}`));
    emit("decided");
  } catch (error) {
    card.busy = false;
    card.problem = t(`Did not work: ${errorText(error)}`, `没有成功：${errorText(error)}`);
  }
}
</script>

<template>
  <div class="approvals">
    <template v-for="card in cards" :key="card.p.id">
      <p v-if="card.done" class="decided">{{ card.done }}</p>
      <section v-else class="approval">
        <div class="approval-head"><AppIcon :name="memory ? 'memory' : 'skills'" :size="15" /><span class="what">{{ badge(card.p) }}</span></div>
        <p v-if="memory" class="approval-body words">{{ card.p.content }}</p>
        <div v-else class="approval-body words">
          <p>{{ card.p.title }}{{ t(": ", "：") }}{{ card.p.description }}</p>
          <pre class="recipe">{{ card.p.instructions }}</pre>
        </div>
        <div class="approval-actions">
          <button type="button" class="primary" :disabled="card.busy" @click="act(card, true)">
            {{ memory ? t("Remember", "记住") : t("Adopt", "采用") }}</button>
          <button type="button" class="ghost" :disabled="card.busy" @click="act(card, false)">
            {{ memory ? t("Don't remember", "不记") : t("Decline", "不要") }}</button>
          <span v-if="memory" class="note">{{ t(`Source: ${card.p.source}. Once remembered, later tasks carry it; forget it any time under Memory.`,
            `来源：${card.p.source}。记住后，以后的任务会带上它；随时可以在「记忆」里忘掉。`) }}</span>
          <span v-else class="note">{{ t(`Why: ${card.p.reason}. Once adopted, fitting tasks carry it; undo it any time under Skills.`,
            `起因：${card.p.reason}。采用后，合适的任务会带上它；随时可以在「技能」里撤销。`) }}</span>
        </div>
        <p class="problem">{{ card.problem }}</p>
      </section>
    </template>
  </div>
</template>
