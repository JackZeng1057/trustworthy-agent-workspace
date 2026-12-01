<script setup lang="ts">
// Provider 配置 (design.md 5.13): the model service; the API key is write-only.
import { onMounted, ref } from "vue";
import { api, errorText, send } from "../api";
import { folderName, tokens } from "../format";
import { app, refreshInfo } from "../stores/app";
import InfoRows from "./InfoRows.vue";
import ModelCards from "./ModelCards.vue";
import PageFrame from "./PageFrame.vue";
import ProviderProfiles from "./ProviderProfiles.vue";

interface Settings { base_url: string; default_model: string; configured: boolean; overridden: string[]; file: string;
  key_saved_here: boolean; models: { id: string; context_limit_tokens: number; images: string; documents: string }[] }
const data = ref<Settings | null>(null);
const profiles = ref<InstanceType<typeof ProviderProfiles> | null>(null);
const cards = ref(0); // bumped after a change: the model cards load once, so they are rebuilt
const f = ref({ url: "", key: "", models: "", fallback: "", limit: "", images: "", documents: "" });
const problem = ref("");
const saving = ref(false);
const split = (text: string) => text.split(/[,，\s]+/).map((s) => s.trim()).filter(Boolean);

async function load() {
  const d = await api<Settings>("/ui/config/provider");
  data.value = d;
  f.value = { url: d.base_url, key: "", models: d.models.map((m) => m.id).join(", "), fallback: d.default_model,
    limit: String(d.models[0]?.context_limit_tokens || ""),
    images: d.models.filter((m) => m.images === "supported").map((m) => m.id).join(", "),
    documents: d.models.filter((m) => m.documents === "supported").map((m) => m.id).join(", ") };
}
onMounted(load);

async function save() {
  problem.value = "";
  saving.value = true;
  const body: Record<string, unknown> = { base_url: f.value.url.trim(), models: split(f.value.models),
    default_model: f.value.fallback.trim(), with_images: split(f.value.images), with_documents: split(f.value.documents) };
  if (f.value.key) body.api_key = f.value.key;
  if (f.value.limit) body.context_limit = Number(f.value.limit);
  try {
    await send("PUT", "/ui/config/provider", body);
    await refreshInfo();
    await load();
    await profiles.value?.load(); // the profile in use may now differ from its file
    cards.value += 1;
  } catch (error) {
    problem.value = `没有保存：${errorText(error)}`;
  } finally {
    saving.value = false;
  }
}
async function switched() {
  await refreshInfo();
  await load();
  cards.value += 1;
}
const summary = (d: Settings): [string, string][] => [["Base URL", d.base_url || "—"], ["默认模型", d.default_model],
  ["上下文上限", `${tokens(app.info!.context_limit)} Token`],
  ["工作区白名单", app.info!.workspaces.map(folderName).join("、") || "未配置（只能不带工作区提问）"]];
</script>

<template>
  <PageFrame eyebrow="Local Provider" title="模型服务配置" lead="改完保存立即生效，不用重启。密钥只写不读：页面和接口都拿不到它。">
    <ProviderProfiles ref="profiles" @changed="switched" />
    <section class="card">
      <h2>当前设置</h2>
      <template v-if="data">
        <InfoRows :rows="summary(data)" />
        <div v-if="!data.configured" class="notice">这个服务用的是程序里直接给的模型（比如测试或演示），不能在这里改。</div>
        <template v-else>
          <div v-if="data.overridden.length" class="notice">这些设置由环境变量固定，这里改了也不生效：{{ data.overridden.join("、") }}</div>
          <form class="memory-form" @submit.prevent="save">
            <label class="field edit"><span>Base URL</span><input v-model="f.url" maxlength="500" aria-label="Base URL"></label>
            <label class="field edit"><span>{{ data.key_saved_here ? "API Key（已保存，留空不改）" : "API Key（留空沿用现在的）" }}</span>
              <input v-model="f.key" type="password" maxlength="500" autocomplete="off" aria-label="API Key"></label>
            <label class="field edit"><span>模型（逗号隔开）</span><input v-model="f.models" maxlength="2000" aria-label="模型（逗号隔开）"></label>
            <label class="field edit"><span>默认模型</span><input v-model="f.fallback" maxlength="200" aria-label="默认模型"></label>
            <label class="field edit"><span>上下文上限（Token）</span><input v-model="f.limit" type="number" min="1000" aria-label="上下文上限（Token）"></label>
            <label class="field edit"><span>能看图片的模型（逗号隔开）</span><input v-model="f.images" aria-label="能看图片的模型（逗号隔开）"></label>
            <label class="field edit"><span>能读 PDF 的模型（逗号隔开）</span><input v-model="f.documents" aria-label="能读 PDF 的模型（逗号隔开）"></label>
            <button type="submit" class="primary" :disabled="saving">保存并切换</button>
            <p class="problem">{{ problem }}</p>
          </form>
          <div class="notice calm">保存到 {{ data.file }}（只有你能读）；不会改 ~/.taw/config.env（模型密钥文件，只读）。换 Base URL 时必须重新填 API Key，免得密钥被发到别的地址。</div>
        </template>
      </template>
    </section>
    <h2 class="section-title">可用模型与战绩</h2>
    <p class="lead">自动选模型：先按硬条件筛掉不合适的，再按规则打分；同类任务攒够 5 次记录后，实测战绩也计入。</p>
    <ModelCards :key="cards" />
  </PageFrame>
</template>
