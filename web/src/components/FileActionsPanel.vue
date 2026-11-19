<script setup lang="ts">
// 文件操作: every proposed file change, its diff and audit trail; approve, reject, undo.
import { onMounted, ref } from "vue";
import { api, errorText, post } from "../api";
import { clock, folderName } from "../format";
import { ACTION_STATUS, type Action, actionTitle, decideAction } from "../stores/decisions";
import DiffBlock from "./DiffBlock.vue";
import PageFrame from "./PageFrame.vue";

interface Full { diff: string; diff_truncated: boolean; audit: { at: number; type: string }[] }
interface Row { action: Action; open?: boolean; full?: Full; problem?: string; armed?: boolean }
const rows = ref<Row[]>([]);
const loaded = ref(false);

async function load() {
  rows.value = (await api<Action[]>("/actions?limit=200")).map((action) => ({ action }));
  loaded.value = true;
}
onMounted(load);

async function show(row: Row) {
  row.open = !row.open;
  if (row.open && !row.full) row.full = await api<Full>(`/actions/${row.action.id}`);
}

async function run(row: Row, work: () => Promise<unknown>) {
  row.problem = "";
  try { await work(); await load(); } catch (error) { row.problem = `没有成功：${errorText(error)}`; }
}

function undo(row: Row) { // the second click confirms; no native dialog
  if (row.armed) void run(row, () => post(`/actions/${row.action.id}/rollback`));
  else row.armed = true;
}
</script>

<template>
  <PageFrame eyebrow="Workspace actions" title="文件操作"
             lead="Agent 只能提议修改。每一处都要你看过改动、点了批准才写入；写入后回读核对，可以撤销。">
    <div class="page-actions"><button type="button" class="ghost" @click="load">刷新</button></div>
    <ul class="action-list">
      <li v-if="loaded && !rows.length" class="empty-hint">还没有文件修改。在对话里让 Agent 改文件，提议会出现在这里。</li>
      <li v-for="row in rows" :key="row.action.id" class="action-row">
        <div class="action-head">
          <div class="what"><b>{{ actionTitle(row.action) }}</b>
            <small>{{ folderName(row.action.workspace_root) }} · {{ clock(row.action.updated) }}{{
              row.action.decided_by ? ` · ${row.action.decided_by}` : "" }}</small></div>
          <span :class="`badge ${ACTION_STATUS[row.action.status]?.[1] || ''}`">
            {{ ACTION_STATUS[row.action.status]?.[0] || row.action.status }}</span>
          <button type="button" class="ghost" @click="show(row)">查看改动</button>
          <button v-if="row.action.status === 'verified'" type="button" class="ghost warn"
                  :title="`把 ${row.action.path} 恢复成修改前的样子`" @click="undo(row)">
            {{ row.armed ? "确认撤销？" : "撤销" }}</button>
          <template v-if="row.action.status === 'proposed'">
            <!-- Approve only what was opened and shown in full; rejecting needs no diff. -->
            <button type="button" class="primary" :disabled="!row.full || row.full.diff_truncated"
                    :title="!row.full ? '先点「查看改动」看过再批准' : row.full.diff_truncated ? '改动太长，网页显示不全：请在终端用 taw action approve 批准' : ''"
                    @click="run(row, () => decideAction(row.action, true))">批准</button>
            <button type="button" class="ghost" @click="run(row, () => decideAction(row.action, false))">拒绝</button>
          </template>
        </div>
        <p class="problem">{{ row.problem }}</p>
        <div v-if="row.open && row.full" class="action-detail">
          <DiffBlock :text="row.full.diff" :truncated="row.full.diff_truncated" />
          <ol class="audit"><li v-for="(e, i) in row.full.audit" :key="i">{{ clock(e.at) }} {{ e.type.replace("action.", "") }}</li></ol>
        </div>
      </li>
    </ul>
  </PageFrame>
</template>
