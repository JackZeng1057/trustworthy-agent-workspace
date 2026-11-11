"""What a workspace brings itself: SKILL.md files and project rules (agent.md 5.10).

Ported from TAW's `project-skills.ts` and `project-instructions.ts`. Only plain
files inside the workspace are read (no symlinks, nothing outside the root), each
up to a fixed size, so a workspace cannot make a task read anything else.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from taw_py.domain.skills import Skill

SKILL_DIRS = (".agent/skills", ".agents/skills", ".claude/skills", ".codex/skills")
MAX_SKILL_FILES = 64
MAX_SKILL_BYTES = 16_384
RULE_FILES = ("AGENT.md", "AGENTS.md")
RULES_DIR = ".agent/rules"
MAX_RULE_FILES = 15
# Rules ride in every request of the task: about 2,000 estimated tokens at most.
RULES_BUDGET_CHARS = 8_000


@dataclass(frozen=True)
class ProjectRules:
    sources: tuple[str, ...] = ()
    text: str = ""
    truncated: bool = False


def _safe_text(root: Path, relative: str, limit: int) -> tuple[str, bool] | None:
    """The file's text when it is a regular file inside `root`; None otherwise."""
    path = root / relative
    try:
        if path.is_symlink() or not path.is_file():
            return None
        resolved = path.resolve(strict=True)
    except OSError:
        return None
    if root not in resolved.parents:
        return None
    with resolved.open("rb") as handle:
        raw = handle.read(limit + 1)
    return raw[:limit].decode("utf-8", errors="replace"), len(raw) > limit


def _frontmatter(text: str) -> tuple[dict[str, str], str]:
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---", 4)
    if end < 0:
        return {}, text
    fields: dict[str, str] = {}
    for line in text[4:end].splitlines():
        key, sep, value = line.partition(":")
        if sep and key.strip() and not line.startswith((" ", "\t")):
            fields[key.strip()] = value.strip().strip("'\"")
    return fields, text[end + 4 :].lstrip("-").strip()


def _skill_files(root: Path) -> list[str]:
    found: list[str] = []
    for directory in SKILL_DIRS:
        base = root / directory
        if base.is_symlink() or not base.is_dir():
            continue
        found += [f"{directory}/{entry.name}/SKILL.md" for entry in base.iterdir()
                  if entry.is_dir() and not entry.is_symlink()]  # fmt: skip
    return sorted(found)[:MAX_SKILL_FILES]


def project_skills(workspace_root: str | None) -> list[Skill]:
    """Every readable SKILL.md of the workspace, named by its frontmatter or its folder."""
    if not workspace_root:
        return []
    root = Path(workspace_root).resolve()
    skills: list[Skill] = []
    for source in _skill_files(root):
        loaded = _safe_text(root, source, MAX_SKILL_BYTES)
        if loaded is None:
            continue
        fields, body = _frontmatter(loaded[0])
        folder = source.split("/")[-2]
        name = fields.get("name") or folder
        words = fields.get("keywords", "").replace(",", " ").split()
        skills.append(Skill(
            name=name[:48], title=name[:80], description=fields.get("description", "")[:300],
            instructions=body or "(empty)", keywords=(*words, *folder.split("-")),
            source="project", origin=source,
        ))  # fmt: skip
    return skills


def project_rules(workspace_root: str | None) -> ProjectRules:
    """AGENT.md, AGENTS.md and .agent/rules/*.md, in that order, within the budget."""
    if not workspace_root:
        return ProjectRules()
    root = Path(workspace_root).resolve()
    rules_dir = root / RULES_DIR
    extra = []
    if rules_dir.is_dir() and not rules_dir.is_symlink():
        extra = sorted(f"{RULES_DIR}/{p.name}" for p in rules_dir.glob("*.md"))[:MAX_RULE_FILES]
    sections: list[str] = []
    sources: list[str] = []
    room, truncated = RULES_BUDGET_CHARS, False
    for source in (*RULE_FILES, *extra):
        loaded = _safe_text(root, source, RULES_BUDGET_CHARS)
        if loaded is None or not loaded[0].strip():
            continue
        text, cut = loaded[0].strip(), loaded[1]
        if len(text) > room:
            text, cut = text[:room], True
        sections.append(f"[{source}]\n{text}")
        sources.append(source)
        room -= len(text)
        if cut or room <= 0:
            truncated = True
            break
    return ProjectRules(tuple(sources), "\n\n".join(sections), truncated)
