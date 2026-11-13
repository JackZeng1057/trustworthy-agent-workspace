<script setup lang="ts">
// 记忆: write a note, decide what the agent proposed, see and forget what is remembered.
import { computed, onMounted, ref } from "vue";
import { api, errorText, post } from "../api";
import { clock, folderName } from "../format";
import { app } from "../stores/app";
import { CLASSES, KINDS, noteWhere, type Proposal } from "../stores/decisions";
import PageFrame from "./PageFrame.vue";
import ProposalCards from "./ProposalCards.vue";

interface Note { id: string; content: string; kind: string; scope: string; classification?: string; source: string;
  created: number; uses: number; version: number; status: string }
const STATUS: Record<string, [string, string]> = { active: ["生效中", "green"], superseded: ["已被替换", ""], revoked: ["已忘掉", ""] };
const waiting = ref<Proposal[] | null>(null);
const notes = ref<Note[] | null>(null);
const teams = ref<string[]>([]);
const armed = ref<string | null>(null);
const form = ref({ text: "", kind: "procedural", place: "", level: "internal" });
const problem = ref("");
const team = computed(() => (form.value.place.startsWith("team:") ? form.value.place.slice(5) : null));
const visits = ref(0); // redraws the proposal cards after a decision

async function load() {
  [waiting.value, notes.value] = await Promise.all([api<Proposal[]>("/memory/proposals?status=proposed"), api<Note[]>("/memory")]);
  visits.value += 1;
}
onMounted(async () => {
  void load();
  try { // the teams the caller belongs to, when enterprise features are on
    const status = await api<any>("/enterprise/status");
    teams.value = status.enabled && status.you ? status.you.teams : [];
  } catch { /* none */ }
});

async function save() {
  const content = form.value.text.trim();
  if (!content) return;
  problem.value = "";
  const body = team.value ? { kind: form.value.kind, content, team: team.value, classification: form.value.level }
    : { kind: form.value.kind, content, workspace: form.value.place || null };
  try {
    await post("/memory", body);
    form.value.text = "";
    await load();
  } catch (error) {
    problem.value = `没有记：${errorText(error)}`;
  }
}

async function forget(note: Note) { // the second click confirms
  if (armed.value !== note.id) { armed.value = note.id; return; }
  await post(`/memory/${note.id}/revoke`);
  await load();
}
</script>

<template>
  <PageFrame eyebrow="Governed memory" title="记忆"
             lead="Agent 只能提议记住什么，你同意了才生效。做法每次任务都带上；知识和经历只在和问题相关时带上。">
    <form class="memory-form" @submit.prevent="save">
      <textarea v-model="form.text" rows="2" maxlength="500" placeholder="比如：回答用中文；测试用 uv run pytest 跑" aria-label="要记住的话"></textarea>
      <div class="memory-form-bar">
        <select v-model="form.kind" aria-label="类别"><option v-for="(label, value) in KINDS" :key="value" :value="value">{{ label }}</option></select>
        <select v-model="form.place" aria-label="范围">
          <option value="">全局（所有工作区）</option>
          <option v-for="root in app.info?.workspaces || []" :key="root" :value="root">只在 {{ folderName(root) }}</option>
          <option v-for="t in teams" :key="t" :value="`team:${t}`">团队 {{ t }}（成员可见）</option>
        </select>
        <select v-show="team" v-model="form.level" aria-label="密级">
          <option v-for="(label, value) in CLASSES" :key="value" :value="value">密级：{{ label }}</option></select>
        <button type="submit" class="primary">记住</button>
      </div>
      <p class="problem">{{ problem }}</p>
    </form>
    <h2 class="section-title">等你决定</h2>
    <p v-if="waiting && !waiting.length" class="decided">没有等你决定的记忆。</p>
    <ProposalCards v-if="waiting?.length" :key="visits" kind="memory" :proposals="waiting" @decided="load" />
    <h2 class="section-title">已经记住的</h2>
    <ul class="action-list">
      <li v-if="notes && !notes.length" class="empty-hint">还没有记忆。上面可以自己写一条，或者在对话里让 Agent 提议。</li>
      <li v-for="note in notes || []" :key="note.id" class="action-row">
        <div class="action-head">
          <div class="what"><b>{{ note.content }}</b>
            <small>{{ KINDS[note.kind] }} · {{ noteWhere(note.scope, note.classification) }} · 来源 {{ note.source }} · {{
              clock(note.created) }} · 被 {{ note.uses }} 个任务用过{{ note.version > 1 ? ` · 第 ${note.version} 版` : "" }}</small></div>
          <span :class="`badge ${STATUS[note.status]?.[1] || ''}`">{{ STATUS[note.status]?.[0] || note.status }}</span>
          <button v-if="note.status === 'active'" type="button" class="ghost warn" title="以后的任务不再带上这条"
                  @click="forget(note)">{{ armed === note.id ? "确认忘掉？" : "忘掉" }}</button>
        </div>
      </li>
    </ul>
  </PageFrame>
</template>
