<script setup lang="ts">
// Enterprise status (design.md 5.22.1): who you are here, what you may do, the policy and
// the latest recorded decisions. Read-only; tokens never reach the page.
import { onMounted, ref } from "vue";
import { api } from "../api";
import { locale } from "../format";
import { t } from "../i18n";
import InfoRows from "./InfoRows.vue";

const codes = (): Record<string, string> => ({ allowed: t("Allowed", "允许"),
  unknown_member: t("Not a listed member", "不是在册成员"),
  permission_denied: t("The role lacks this permission", "角色没有这项权限"),
  policy_denied: t("The organization's policy does not allow it", "组织策略不允许"),
  task_budget_exceeded: t("Over the budget limit", "预算超过上限") });
const list = (items: string[]) => items.join(t(", ", "、"));
const status = ref<any>(null);
const problem = ref(false);
onMounted(async () => {
  try { status.value = await api("/enterprise/status"); } catch { problem.value = true; }
});

function rows(s: any): [string, string][] {
  const p = s.policy;
  const none = t("None", "无");
  const calls = [p.max_task_budget.max_model_calls, p.max_task_budget.max_tool_calls];
  return [[t("Organization", "组织"), t(`${s.organization} (deny by default)`, `${s.organization}（默认拒绝）`)],
    [t("You are", "你是"), s.you ? t(`${s.you.id} (${list(s.you.roles)})`, `${s.you.id}（${list(s.you.roles)}）`)
      : t("Not a listed member", "不是在册成员")],
    [t("Your permissions", "你的权限"), s.you ? list(s.you.permissions) : none],
    [t("Members", "成员"), t(`${s.members.active} active, ${s.members.disabled} disabled`,
      `在用 ${s.members.active} 人，停用 ${s.members.disabled} 人`)],
    [t("Network", "联网"), p.external_network ? t("Allowed", "允许") : t("Not allowed", "不允许")],
    [t("MCP servers", "MCP 服务"), list(p.allowed_mcp_servers) || none],
    [t("Capability packs", "能力包"), p.allowed_packs === null ? t("All built-in packs", "全部内置包") : list(p.allowed_packs) || none],
    [t("Industries", "行业"), list(p.allowed_industries || []) || t("None (no industry packs)", "无（不用行业包）")],
    [t("Data classifications", "数据密级"), list(p.allowed_data_classifications)],
    [t("Per-task limit", "单个任务上限"), t(`${calls[0]} model calls, ${calls[1]} tool calls`, `模型 ${calls[0]} 次、工具 ${calls[1]} 次`)],
    [t("Decisions recorded", "判定记录"), t(`${s.decisions.total}, ${s.decisions.denied} denied`,
      `${s.decisions.total} 次，其中拒绝 ${s.decisions.denied} 次`)]];
}
const when = (at: number) => new Date(at * 1000).toLocaleString(locale(), { hour12: false });
</script>

<template>
  <section class="card">
    <h2>{{ t("Enterprise permissions", "企业权限") }}</h2>
    <p v-if="problem" class="problem">{{ t("Cannot read the enterprise status.", "读不到企业状态。") }}</p>
    <p v-else-if="status && !status.enabled" class="lead">
      {{ t("Off: single-person use. Add ~/.taw/enterprise.json to check every action against roles and the organization's policy.",
           "未开启：单人使用。放一个 ~/.taw/enterprise.json 即按角色和组织策略逐次判定。") }}</p>
    <template v-else-if="status">
      <InfoRows :rows="rows(status)" />
      <h3>{{ t("Recent decisions", "最近的判定") }}</h3>
      <ul v-if="status.recent.length" class="bullets">
        <li v-for="(d, i) in status.recent.slice(0, 10)" :key="i">
          <b>{{ d.allowed ? t("Allowed", "允许") : t("Denied", "拒绝") }}　</b>{{ when(d.at) }} · {{ d.principal }} · {{ d.permission }} · {{ d.resource }}
          <template v-if="!d.allowed">{{ t(" (", "（") }}{{ codes()[d.code] || d.code }}{{ d.reason ? t(`: ${d.reason}`, `：${d.reason}`) : "" }}{{ t(")", "）") }}</template>
        </li>
      </ul>
      <p v-else class="lead">{{ t("Nothing recorded yet.", "还没有记录。") }}</p>
    </template>
  </section>
</template>
