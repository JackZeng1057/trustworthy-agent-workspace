<script setup lang="ts">
// File changes (文件操作): every proposed file change, its diff and audit trail; approve, reject, undo.
import { onMounted, ref } from "vue";
import { api, errorText, post } from "../api";
import { clock, folderName } from "../format";
import { t } from "../i18n";
import { type Action, actionTitle, decideAction, statusOf } from "../stores/decisions";
import DiffBlock from "./DiffBlock.vue";
import AppIcon from "./AppIcon.vue";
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
  try { await work(); await load(); } catch (error) {
    row.problem = t(`Did not work: ${errorText(error)}`, `没有成功：${errorText(error)}`);
  }
}

function undo(row: Row) { // the second click confirms; no native dialog
  if (row.armed) void run(row, () => post(`/actions/${row.action.id}/rollback`));
  else row.armed = true;
}
</script>

<template>
  <PageFrame :title="t('File changes', '文件操作')"
             :lead="t('The agent can only propose changes. Each one is written only after you have seen it and approved it; it is read back after writing and can be undone.',
                      'Agent 只能提议修改。每一处都要你看过改动、点了批准才写入；写入后回读核对，可以撤销。')">
    <template #actions><button type="button" class="icon-btn" :title="t('Refresh', '刷新')" :aria-label="t('Refresh', '刷新')" @click="load">
      <AppIcon name="refresh" :size="15" /></button></template>
    <ul class="group">
      <li v-if="loaded && !rows.length" class="empty">{{ t("No file changes yet. Ask the agent to change a file in a conversation, and its proposals appear here.",
        "还没有文件修改。在对话里让 Agent 改文件，提议会出现在这里。") }}</li>
      <li v-for="row in rows" :key="row.action.id" class="row">
        <div class="row-main">
          <div class="what"><b>{{ actionTitle(row.action) }}</b>
            <small>{{ folderName(row.action.workspace_root) }} · {{ clock(row.action.updated) }}{{
              row.action.decided_by ? ` · ${row.action.decided_by}` : "" }}</small></div>
          <span :class="`badge ${statusOf(row.action)[1]}`">
            {{ statusOf(row.action)[0] }}</span>
          <div class="acts"><button type="button" class="bare" :aria-expanded="!!row.open" @click="show(row)">{{ row.open ? t("Hide change", "收起改动") : t("View change", "查看改动") }}</button>
          <button v-if="row.action.status === 'verified' && row.action.operation !== 'call'" type="button" class="bare" :class="{ danger: row.armed }"
                  :title="t(`Restore ${row.action.path} to how it was before`, `把 ${row.action.path} 恢复成修改前的样子`)" @click="undo(row)">
            {{ row.armed ? t("Confirm undo?", "确认撤销？") : t("Undo", "撤销") }}</button>
          <template v-if="row.action.status === 'proposed'">
            <!-- Approve only what was opened and shown in full; rejecting needs no diff. -->
            <button type="button" class="primary" :disabled="!row.full || row.full.diff_truncated"
                    :title="!row.full ? t('Open View change first, then approve', '先点「查看改动」看过再批准')
                      : row.full.diff_truncated ? t('The change is too long to show in full here: approve it with taw action approve in the terminal', '改动太长，网页显示不全：请在终端用 taw action approve 批准') : ''"
                    @click="run(row, () => decideAction(row.action, true))">{{ t("Approve", "批准") }}</button>
            <button type="button" class="ghost" @click="run(row, () => decideAction(row.action, false))">{{ t("Reject", "拒绝") }}</button>
          </template></div>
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
