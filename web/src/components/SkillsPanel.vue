<script setup lang="ts">
// Skills (技能): decide proposals, switch packs, approved versions (undo), project skills, write one.
import { onMounted, ref } from "vue";
import { api, post } from "../api";
import { clock, folderName } from "../format";
import { t } from "../i18n";
import { app } from "../stores/app";
import type { Proposal } from "../stores/decisions";
import PageFrame from "./PageFrame.vue";
import ProposalCards from "./ProposalCards.vue";
import SkillForm from "./SkillForm.vue";

interface Pack { id: string; title: string; description: string; enabled: boolean; industry?: string; version?: string;
  skills: { title: string }[] }
interface Version { name: string; title: string; version: number; description: string; created: number; status: string;
  instructions: string }
interface Found { packs: Pack[]; versions: Version[]; project: { name: string; origin: string; description: string }[];
  rules: { sources: string[] } }
const STATUS: Record<string, [string, string]> = {
  get active(): [string, string] { return [t("Active", "生效中"), "green"]; },
  get superseded(): [string, string] { return [t("Older version", "旧版本"), ""]; },
  get revoked(): [string, string] { return [t("Undone", "已撤销"), ""]; },
};
const workspace = app.current?.workspace || app.workspace || app.info?.workspaces?.[0] || "";
const waiting = ref<Proposal[] | null>(null);
const found = ref<Found | null>(null);
const armed = ref<string | null>(null);
const visits = ref(0);

async function load() {
  const query = workspace ? `?workspace=${encodeURIComponent(workspace)}` : "";
  [waiting.value, found.value] = await Promise.all([api<Proposal[]>("/skills/proposals?status=proposed"), api<Found>(`/skills${query}`)]);
  visits.value += 1;
}
onMounted(load);

function packName(pack: Pack): string {
  const industry = pack.industry ? t(` · industry pack ${pack.industry} v${pack.version}`, ` · 行业包 ${pack.industry} v${pack.version}`) : "";
  return t(`${pack.title} (${pack.id}${industry})`, `${pack.title}（${pack.id}${industry}）`);
}

async function flip(pack: Pack) {
  await post(`/skills/packs/${pack.id}`, { enabled: !pack.enabled });
  await load();
}
async function revoke(skill: Version) { // the second click confirms
  if (armed.value !== skill.name) { armed.value = skill.name; return; }
  await post(`/skills/${skill.name}/revoke`);
  await load();
}
</script>

<template>
  <PageFrame eyebrow="Capability packs · Skill review" :title="t('Skills', '技能')"
             :lead="t('Each task picks the best-fitting skills for its question (up to 3, 3,000 characters in all). The agent can only propose new skills; they take effect once you adopt them, and a changed skill can be undone to its previous version.',
                      '每个任务按问题挑最合适的技能（最多 3 个，合计不超过 3000 字）。Agent 只能提议新技能，你采用了才生效；改过的技能可以撤销回上一版。')">
    <h2 class="section-title">{{ t("Waiting for you", "等你决定") }}</h2>
    <p v-if="waiting && !waiting.length" class="decided">{{ t("No skills waiting for you.", "没有等你决定的技能。") }}</p>
    <ProposalCards v-if="waiting?.length" :key="visits" kind="skills" :proposals="waiting" @decided="load" />
    <h2 class="section-title">{{ t("Built-in capability packs", "内置能力包") }}</h2>
    <ul class="action-list">
      <li v-for="pack in found?.packs || []" :key="pack.id" class="action-row">
        <div class="action-head">
          <div class="what"><b>{{ packName(pack) }}</b>
            <small>{{ pack.description }} {{ t("Skills:", "技能：") }}{{ t(" ", "") }}{{ pack.skills.map((s) => s.title).join(t(", ", "、")) }}</small></div>
          <span :class="`badge ${pack.enabled ? 'green' : ''}`">{{ pack.enabled ? t("On", "启用") : t("Off", "停用") }}</span>
          <button type="button" class="ghost"
                  :title="pack.enabled ? t('Later tasks no longer pick skills from this pack', '以后的任务不再从这个包里挑技能')
                    : t('Later tasks may pick skills from this pack', '以后的任务可以从这个包里挑技能')"
                  @click="flip(pack)">{{ pack.enabled ? t("Turn off", "停用") : t("Turn on", "启用") }}</button>
        </div>
      </li>
    </ul>
    <h2 class="section-title">{{ t("Skills you adopted", "你采用的技能") }}</h2>
    <ul class="action-list">
      <li v-if="found && !found.versions.length" class="empty-hint">{{ t("None yet. Write one below, or let the agent propose one in a conversation.",
        "还没有。下面可以自己写一个，或者在对话里让 Agent 提议。") }}</li>
      <li v-for="skill in found?.versions || []" :key="`${skill.name}-${skill.version}`" class="action-row">
        <div class="action-head">
          <div class="what"><b>{{ skill.name }} · {{ skill.title }}</b>
            <small>{{ t(`Version ${skill.version}`, `第 ${skill.version} 版`) }} · {{ skill.description }} · {{ clock(skill.created) }}</small></div>
          <span :class="`badge ${STATUS[skill.status]?.[1] || ''}`">{{ STATUS[skill.status]?.[0] || skill.status }}</span>
          <button v-if="skill.status === 'active'" type="button" class="ghost warn" :title="t('Turn off this version; the previous one, if any, comes back', '停用当前版本；有上一版时自动回到上一版')"
                  @click="revoke(skill)">{{ armed === skill.name ? t("Confirm undo?", "确认撤销？") : t("Undo this version", "撤销这一版") }}</button>
        </div>
        <pre class="skill-text">{{ skill.instructions }}</pre>
      </li>
    </ul>
    <SkillForm @saved="load" />
    <h2 class="section-title">{{ workspace ? t(`From the project (${folderName(workspace)})`, `项目自带（${folderName(workspace)}）`)
      : t("From the project", "项目自带") }}</h2>
    <ul class="action-list">
      <li v-if="!workspace" class="empty-hint">{{ t("Pick a workspace to see the project's own skills and rules.", "选了工作区才会显示项目自带的技能和规则。") }}</li>
      <li v-else-if="found && !found.project.length && !found.rules.sources.length" class="empty-hint">
        {{ t(`${folderName(workspace)} has no SKILL.md, AGENT.md or .agent/rules/*.md.`, `${folderName(workspace)} 里没有 SKILL.md、AGENT.md 或 .agent/rules/*.md。`) }}</li>
      <li v-for="source in found?.rules.sources || []" :key="source" class="action-row">
        {{ t(`Project rules · ${source} (every task in this workspace carries them)`, `项目规则 · ${source}（这个工作区的每个任务都会带上）`) }}</li>
      <li v-for="skill in found?.project || []" :key="skill.name" class="action-row">{{ skill.name }} · {{ skill.origin }} · {{ skill.description }}</li>
    </ul>
  </PageFrame>
</template>
