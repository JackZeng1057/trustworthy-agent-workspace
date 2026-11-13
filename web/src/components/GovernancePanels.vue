<script setup lang="ts">
// 能力与安全: the model in use, the safety boundaries, and enterprise permissions.
import { tokens } from "../format";
import { app } from "../stores/app";
import EnterpriseCard from "./EnterpriseCard.vue";
import PageFrame from "./PageFrame.vue";

const info = app.info!;
const facts: [string, string][] = [["Model", info.model], ["Provider", info.provider.host || "—"],
  ["Protocol", "OpenAI 兼容接口"], ["Transport", info.provider.https ? "HTTPS" : "HTTP（仅限本机）"],
  ["Context", `${tokens(info.context_limit)} Token`], ["Search", info.search]];
const points: [string, string][] = [
  ["不可信内容分区", "用户问题、文件内容和工具结果都只当数据，不能改写系统规则。"],
  ["改文件要你批准", "Agent 只能提议修改：你看过改动、点了批准才写入，写完回读核对，可以撤销；它不能批准自己的提议，也不执行命令。"],
  ["记忆要你同意", "Agent 只能提议记住什么；你看过原文、点了记住才生效，随时可以忘掉。像密钥的内容不会被记住。"],
  ["工作区白名单", `只能用 TAW_WORKSPACES 下的目录（现在 ${info.workspaces.length} 个），符号链接逃逸会被拒绝。`],
  ["访问口令", info.token_required ? "已启用：除健康检查外都要口令。" : "未启用：服务只监听本机地址。"],
  ["MCP 隔离", "默认按有副作用处理；服务器拿不到模型密钥。"],
  ["网页", "模型和文件的文字只当文字显示；页面只加载本站脚本，禁止被嵌入。"],
  ["上下文安全网", info.compaction ? "上下文快满时才收起旧的只读结果，模型没看过的不收。" : "已关闭。"],
];
</script>

<template>
  <PageFrame eyebrow="Runtime" title="能力与安全" lead="模型、工具和安全边界都在这里检查。">
    <section class="card">
      <h2>当前使用的大模型</h2>
      <div class="facts"><div v-for="[k, v] in facts" :key="k"><div class="k">{{ k }}</div><div class="v">{{ v }}</div></div></div>
    </section>
    <section class="card">
      <h2>安全边界</h2>
      <ul class="bullets"><li v-for="[k, v] in points" :key="k"><b>{{ k }}：</b>{{ v }}</li></ul>
    </section>
    <EnterpriseCard />
  </PageFrame>
</template>
