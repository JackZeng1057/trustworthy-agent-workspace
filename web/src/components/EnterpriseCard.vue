<script setup lang="ts">
// Enterprise status (design.md 5.22.1): who you are here, what you may do, the policy and
// the latest recorded decisions. Read-only; tokens never reach the page.
import { onMounted, ref } from "vue";
import { api } from "../api";
import InfoRows from "./InfoRows.vue";

const CODES: Record<string, string> = { allowed: "允许", unknown_member: "不是在册成员",
  permission_denied: "角色没有这项权限", policy_denied: "组织策略不允许", task_budget_exceeded: "预算超过上限" };
const status = ref<any>(null);
const problem = ref(false);
onMounted(async () => {
  try { status.value = await api("/enterprise/status"); } catch { problem.value = true; }
});

function rows(s: any): [string, string][] {
  const p = s.policy;
  return [["组织", `${s.organization}（默认拒绝）`],
    ["你是", s.you ? `${s.you.id}（${s.you.roles.join("、")}）` : "不是在册成员"],
    ["你的权限", s.you ? s.you.permissions.join("、") : "无"],
    ["成员", `在用 ${s.members.active} 人，停用 ${s.members.disabled} 人`],
    ["联网", p.external_network ? "允许" : "不允许"],
    ["MCP 服务", p.allowed_mcp_servers.join("、") || "无"],
    ["能力包", p.allowed_packs === null ? "全部内置包" : p.allowed_packs.join("、") || "无"],
    ["行业", (p.allowed_industries || []).join("、") || "无（不用行业包）"],
    ["数据密级", p.allowed_data_classifications.join("、")],
    ["单个任务上限", `模型 ${p.max_task_budget.max_model_calls} 次、工具 ${p.max_task_budget.max_tool_calls} 次`],
    ["判定记录", `${s.decisions.total} 次，其中拒绝 ${s.decisions.denied} 次`]];
}
const when = (at: number) => new Date(at * 1000).toLocaleString("zh-CN", { hour12: false });
</script>

<template>
  <section class="card">
    <h2>企业权限</h2>
    <p v-if="problem" class="problem">读不到企业状态。</p>
    <p v-else-if="status && !status.enabled" class="lead">
      未开启：单人使用。放一个 ~/.taw/enterprise.json 即按角色和组织策略逐次判定。</p>
    <template v-else-if="status">
      <InfoRows :rows="rows(status)" />
      <h3>最近的判定</h3>
      <ul v-if="status.recent.length" class="bullets">
        <li v-for="(d, i) in status.recent.slice(0, 10)" :key="i">
          <b>{{ d.allowed ? "允许" : "拒绝" }}　</b>{{ when(d.at) }} · {{ d.principal }} · {{ d.permission }} · {{ d.resource }}
          <template v-if="!d.allowed">（{{ CODES[d.code] || d.code }}{{ d.reason ? `：${d.reason}` : "" }}）</template>
        </li>
      </ul>
      <p v-else class="lead">还没有记录。</p>
    </template>
  </section>
</template>
