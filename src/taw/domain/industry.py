"""Industry packs: a checked manifest of skills for one industry (design.md 5.22.4).

Ported from TAW's `industry-pack.ts`: schema, content hash, declarative eval
templates, and the organization-policy checks a pack must pass. Unlike TAW the
pack's skills join the built-in ones (5.10), so tasks can actually pick them.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from taw.domain.enterprise import Permission, Policy
from taw.domain.memory import Classification
from taw.domain.skills import MAX_INSTRUCTIONS_CHARS, NAME, Pack, Skill
from taw.i18n import t

PACK_ID = r"^[a-z][a-z0-9-]{1,31}$"
INDUSTRY = r"^[a-z][a-z0-9._-]{0,63}$"
MAX_FIXTURE_BYTES = 65_536


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class IndustrySkill(_Strict):
    name: str = Field(pattern=NAME)
    title: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=300)
    instructions: str = Field(min_length=1, max_length=MAX_INSTRUCTIONS_CHARS)
    keywords: tuple[str, ...] = Field(default=(), max_length=12)


class Assertion(_Strict):
    path: str = Field(pattern=r"^[a-zA-Z0-9_.-]{1,256}$")
    operator: Literal["exists", "equals", "denied"]
    expected: Any = None


class EvalTemplate(_Strict):
    """A sample shipped with the pack and what must hold in it; checked offline, no model."""

    id: str = Field(pattern=INDUSTRY)
    title: str = Field(min_length=1, max_length=160)
    fixture: dict[str, Any]
    assertions: tuple[Assertion, ...] = Field(min_length=1, max_length=64)

    @field_validator("fixture")
    @classmethod
    def _small(cls, value: dict[str, Any]) -> dict[str, Any]:
        if len(json.dumps(value, ensure_ascii=False).encode()) > MAX_FIXTURE_BYTES:
            raise ValueError(f"eval fixture exceeds {MAX_FIXTURE_BYTES} bytes")
        return value


class IndustryPack(_Strict):
    id: str = Field(pattern=PACK_ID)
    schema_version: Literal[1]
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    industry: str = Field(pattern=INDUSTRY)
    owner: str = Field(min_length=1, max_length=256)
    title: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=300)
    data_classifications: tuple[Classification, ...] = Field(min_length=1, max_length=4)
    required_permissions: tuple[Permission, ...] = Field(default=(), max_length=32)
    skills: tuple[IndustrySkill, ...] = Field(min_length=1, max_length=8)
    eval_templates: tuple[EvalTemplate, ...] = Field(min_length=1, max_length=64)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _unique(self) -> IndustryPack:
        names = [s.name for s in self.skills]
        if len(set(names)) != len(names):
            raise ValueError("skill names must be unique within a pack")
        return self

    def version_key(self) -> tuple[int, ...]:
        return tuple(int(part) for part in self.version.split("."))

    def as_pack(self) -> Pack:
        """The pack as tasks see it, next to the built-in ones."""
        origin = f"industry:{self.id}@{self.version}"
        skills = tuple(
            Skill(
                name=s.name,
                title=s.title,
                description=s.description,
                instructions=s.instructions,
                keywords=s.keywords,
                source="industry",
                pack=self.id,
                origin=origin,
            )
            for s in self.skills
        )
        return Pack(
            id=self.id,
            title=self.title,
            description=self.description,
            skills=skills,
            industry=self.industry,
            version=self.version,
            required=self.required_permissions,
        )


def pack_hash(manifest: dict[str, Any]) -> str:
    """SHA-256 of the canonical JSON without `content_hash` itself."""
    shape = {key: value for key, value in manifest.items() if key != "content_hash"}
    canonical = json.dumps(shape, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def parse(manifest: dict[str, Any]) -> IndustryPack:
    """A valid pack whose hash matches its content, and whose own eval templates pass."""
    pack = IndustryPack.model_validate(manifest)
    if pack_hash(manifest) != pack.content_hash:
        raise ValueError("content_hash does not match the manifest (edit it, then --seal)")
    failed = [t.id for t in pack.eval_templates if not evaluate(t)[0]]
    if failed:
        raise ValueError(f"eval templates failed: {', '.join(failed)}")
    return pack


def evaluate(template: EvalTemplate) -> tuple[bool, int, int]:
    """(passed, assertions held, assertions failed), like TAW's `evaluateIndustryTemplate`."""
    held = sum(1 for a in template.assertions if _holds(template.fixture, a))
    failed = len(template.assertions) - held
    return failed == 0, held, failed


def _holds(fixture: dict[str, Any], assertion: Assertion) -> bool:
    missing = object()
    actual: Any = fixture
    for key in assertion.path.split("."):
        actual = actual.get(key, missing) if isinstance(actual, dict) else missing
    if assertion.operator == "exists":
        return actual is not missing
    if assertion.operator == "denied":
        return actual is False or actual == "denied"
    return actual is not missing and _same(actual, assertion.expected)


def _same(left: Any, right: Any) -> bool:
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


def policy_problem(pack: IndustryPack, policy: Policy) -> str:
    """Why the organization policy keeps this pack away from tasks; empty when it does not."""
    if pack.industry not in policy.allowed_industries:
        return f"industry {pack.industry} is not in allowed_industries"
    if not policy.pack_allowed(pack.id):
        return f"pack {pack.id} is not in allowed_packs"
    denied = [c for c in pack.data_classifications if c not in policy.allowed_data_classifications]
    return f"data classification {', '.join(denied)} is not allowed" if denied else ""


def starter(pack_id: str, industry: str) -> dict[str, Any]:
    """A sealed manifest to start from (`taw enterprise pack new`)."""
    manifest: dict[str, Any] = {
        "id": pack_id,
        "schema_version": 1,
        "version": "0.1.0",
        "industry": industry,
        "owner": t("the person or team who owns this pack", "改成负责这个包的人或部门"),
        "title": t(f"{industry} industry pack", f"{industry} 行业包"),
        "description": t(
            "One sentence for people: what this pack helps a task do.",
            "这个包帮任务做什么，给人看的一句话。",
        ),
        "data_classifications": ["internal"],
        "required_permissions": [],
        "skills": [
            {
                "name": f"{pack_id}-review",
                "title": t("the skill's title", "改成技能标题"),
                "description": t("When to use this skill.", "什么时候用这个技能。"),
                "instructions": "Write the steps a task should follow, the checks it must "
                "make and what it must never claim.",
                "keywords": [industry, "审核", "review"],
            }
        ],
        "eval_templates": [
            {
                "id": "refuses-unapproved",
                "title": t("An unapproved action is refused", "未经批准的操作被拒绝"),
                "fixture": {"decision": {"allowed": False}},
                "assertions": [{"path": "decision.allowed", "operator": "denied"}],
            }
        ],
    }
    manifest["content_hash"] = pack_hash(manifest)
    return manifest
