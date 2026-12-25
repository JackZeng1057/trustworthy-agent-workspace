<script setup lang="ts">
// Capabilities & safety (能力与安全): the model in use, the safety boundaries, and enterprise permissions.
import { computed } from "vue";
import { tokens } from "../format";
import { t } from "../i18n";
import { app } from "../stores/app";
import EnterpriseCard from "./EnterpriseCard.vue";
import InfoRows from "./InfoRows.vue";
import PageFrame from "./PageFrame.vue";
import PageSection from "./PageSection.vue";

const info = app.info!;
const facts = computed((): [string, string][] => [[t("Model", "模型"), info.model], [t("Provider", "服务商"), info.provider.host || "—"],
  [t("Protocol", "接口"), t("OpenAI-compatible", "OpenAI 兼容接口")],
  [t("Transport", "传输"), info.provider.https ? "HTTPS" : t("HTTP (this computer only)", "HTTP（仅限本机）")],
  [t("Context", "上下文上限"), t(`${tokens(info.context_limit)} tokens`, `${tokens(info.context_limit)} Token`)], [t("Search", "检索"), info.search]]);
const points = computed((): [string, string][] => {
  const roots = info.workspaces.length;
  return [
    [t("Untrusted content kept apart", "不可信内容分区"),
      t("Questions, file contents and tool results are treated as data only; they cannot rewrite the system rules.",
        "用户问题、文件内容和工具结果都只当数据，不能改写系统规则。")],
    [t("File changes need your approval", "改文件要你批准"),
      t("The agent can only propose changes: nothing is written until you have seen the change and approved it; it is read back after writing and can be undone. The agent cannot approve its own proposals, and does not run commands.",
        "Agent 只能提议修改：你看过改动、点了批准才写入，写完回读核对，可以撤销；它不能批准自己的提议，也不执行命令。")],
    [t("Memory needs your OK", "记忆要你同意"),
      t("The agent can only propose what to remember; a note takes effect once you have read it and chosen Remember, and you can forget it any time. Anything that looks like a key is never remembered.",
        "Agent 只能提议记住什么；你看过原文、点了记住才生效，随时可以忘掉。像密钥的内容不会被记住。")],
    [t("Workspace allowlist", "工作区白名单"),
      t(`Only folders under TAW_WORKSPACES can be used (${roots} now); symlink escapes are refused.`,
        `只能用 TAW_WORKSPACES 下的目录（现在 ${roots} 个），符号链接逃逸会被拒绝。`)],
    [t("Access token", "访问口令"), info.token_required
      ? t("On: everything but the health check needs the token.", "已启用：除健康检查外都要口令。")
      : t("Off: the service listens on this computer only.", "未启用：服务只监听本机地址。")],
    [t("MCP isolation", "MCP 隔离"),
      t("Treated as having side effects by default; servers never get the model key.", "默认按有副作用处理；服务器拿不到模型密钥。")],
    [t("Web page", "网页"),
      t("Text from models and files is shown as text only; the page loads only its own scripts and cannot be embedded.",
        "模型和文件的文字只当文字显示；页面只加载本站脚本，禁止被嵌入。")],
    [t("Context safety net", "上下文安全网"), info.compaction
      ? t("Old read-only results are folded only when the context is nearly full, and never ones the model has not seen.",
        "上下文快满时才收起旧的只读结果，模型没看过的不收。")
      : t("Off.", "已关闭。")],
  ];
});
</script>

<template>
  <PageFrame :title="t('Capabilities & safety', '能力与安全')"
             :lead="t('What the agent may do here, and what it may not.', 'Agent 在这里能做什么、不能做什么。')">
    <PageSection :title="t('Safety boundaries', '安全边界')">
      <dl class="group specs points"><div v-for="[k, v] in points" :key="k"><dt>{{ k }}</dt><dd>{{ v }}</dd></div></dl>
    </PageSection>
    <PageSection :title="t('Model in use', '当前使用的大模型')"><InfoRows :rows="facts" /></PageSection>
    <EnterpriseCard />
  </PageFrame>
</template>
