<script setup lang="ts">
// Skills (技能): decide proposals, switch packs, approved versions (undo), project skills, write one.
import { onMounted, ref } from "vue";
import { api, post } from "../api";
import { clock, folderName } from "../format";
import { t } from "../i18n";
import { app } from "../stores/app";
import type { Proposal } from "../stores/decisions";
import AppIcon from "./AppIcon.vue";
import PageFrame from "./PageFrame.vue";
import PageSection from "./PageSection.vue";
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
const writing = ref(false);

async function load() {
  const query = workspace ? `?workspace=${encodeURIComponent(workspace)}` : "";
  [waiting.value, found.value] = await Promise.all([api<Proposal[]>("/skills/proposals?status=proposed"), api<Found>(`/skills${query}`)]);
  visits.value += 1;
}
onMounted(load);

function packNote(pack: Pack): string {
  const industry = pack.industry ? t(` Industry pack ${pack.industry} v${pack.version}.`, ` 行业包 ${pack.industry} v${pack.version}。`) : "";
  const names = pack.skills.map((s) => s.title).join(t(", ", "、"));
  return `${pack.description}${industry} ${t(`Skills: ${names}`, `技能：${names}`)}`;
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
  <PageFrame :title="t('Skills', '技能')"
             :lead="t('Each task picks the best-fitting skills for its question (up to 3, 3,000 characters in all). The agent can only propose new skills; they take effect once you adopt them.',
                      '每个任务按问题挑最合适的技能（最多 3 个，合计不超过 3000 字）。Agent 只能提议新技能，你采用了才生效。')">
    <template #actions>
      <button v-if="!writing" type="button" class="primary" @click="writing = true"><AppIcon name="plus" :size="14" />{{ t("Write a skill", "写一个技能") }}</button>
    </template>

    <PageSection v-if="writing" :title="t('New skill', '新技能')">
      <SkillForm @saved="writing = false; load()" @close="writing = false" />
    </PageSection>
    <PageSection v-if="waiting?.length" :title="t('Waiting for you', '等你决定')">
      <ProposalCards :key="visits" kind="skills" :proposals="waiting" @decided="load" />
    </PageSection>

    <PageSection :title="t('Skills you adopted', '你采用的技能')" :note="t('A changed skill can be undone to its previous version.', '改过的技能可以撤销回上一版。')">
      <ul class="group">
        <li v-if="found && !found.versions.length" class="empty">{{ t("None yet. Write one, or let the agent propose one in a conversation.",
          "还没有。可以自己写一个，或者在对话里让 Agent 提议。") }}</li>
        <li v-for="skill in found?.versions || []" :key="`${skill.name}-${skill.version}`" class="row">
          <div class="row-main">
            <div class="what"><b>{{ skill.title }}</b>
              <small>{{ skill.name }} · {{ t(`Version ${skill.version}`, `第 ${skill.version} 版`) }} · {{ skill.description }} · {{ clock(skill.created) }}</small></div>
            <span :class="`badge ${STATUS[skill.status]?.[1] || ''}`">{{ STATUS[skill.status]?.[0] || skill.status }}</span>
            <div v-if="skill.status === 'active'" class="acts"><button type="button" class="bare" :class="{ danger: armed === skill.name }" :title="t('Turn off this version; the previous one, if any, comes back', '停用当前版本；有上一版时自动回到上一版')"
                    @click="revoke(skill)">{{ armed === skill.name ? t("Confirm undo?", "确认撤销？") : t("Undo this version", "撤销这一版") }}</button></div>
          </div>
          <pre class="recipe">{{ skill.instructions }}</pre>
        </li>
      </ul>
    </PageSection>

    <PageSection :title="t('Built-in capability packs', '内置能力包')" :note="t('Tasks pick skills only from the packs that are on.', '任务只从打开的能力包里挑技能。')">
      <ul class="group">
        <li v-for="pack in found?.packs || []" :key="pack.id" class="row row-main">
          <div class="what"><b>{{ pack.title }}</b><small>{{ packNote(pack) }}</small></div>
          <!-- The switch follows the server's answer, not the click. -->
          <label class="toggle"><input type="checkbox" :checked="pack.enabled" :aria-label="pack.title" @click.prevent="flip(pack)"><span class="knob"></span></label>
        </li>
      </ul>
    </PageSection>

    <PageSection :title="workspace ? t(`From the project (${folderName(workspace)})`, `项目自带（${folderName(workspace)}）`) : t('From the project', '项目自带')">
      <ul class="group">
        <li v-if="!workspace" class="empty">{{ t("Pick a workspace to see the project's own skills and rules.", "选了工作区才会显示项目自带的技能和规则。") }}</li>
        <li v-else-if="found && !found.project.length && !found.rules.sources.length" class="empty">
          {{ t(`${folderName(workspace)} has no SKILL.md, AGENT.md or .agent/rules/*.md.`, `${folderName(workspace)} 里没有 SKILL.md、AGENT.md 或 .agent/rules/*.md。`) }}</li>
        <li v-for="source in found?.rules.sources || []" :key="source" class="row row-main"><div class="what"><b>{{ source }}</b>
          <small>{{ t("Project rules: every task in this workspace carries them", "项目规则：这个工作区的每个任务都会带上") }}</small></div></li>
        <li v-for="skill in found?.project || []" :key="skill.name" class="row row-main"><div class="what"><b>{{ skill.name }}</b><small>{{ skill.description }} · {{ skill.origin }}</small></div></li>
      </ul>
    </PageSection>
  </PageFrame>
</template>
