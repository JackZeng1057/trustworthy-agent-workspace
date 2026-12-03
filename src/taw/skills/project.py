"""What a workspace brings itself: SKILL.md files and project rules (design.md 5.10).

Ported from TAW's `project-skills.ts` and `project-instructions.ts`. Only plain
files inside the workspace are read (no symlinks, nothing outside the root), so a
workspace cannot make a task read anything else. Skills are read up to a fixed size;
rules are read whole: the owner wrote them for every task here, and how much context
they take is the owner's call (2026-12-01).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from taw.domain.skills import Skill

SKILL_DIRS = (".agent/skills", ".agents/skills", ".claude/skills", ".codex/skills")
MAX_SKILL_FILES = 64
MAX_SKILL_BYTES = 16_384
RULE_FILES = ("AGENT.md", "AGENTS.md")
RULES_DIR = ".agent/rules"


@dataclass(frozen=True)
class ProjectRules:
    sources: tuple[str, ...] = ()
    text: str = ""


def _safe_text(root: Path, relative: str, limit: int | None) -> tuple[str, bool] | None:
    """The file's text when it is a regular file inside `root`; None otherwise.

    `limit` bytes at most (None: all of it), and whether there was more."""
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
        raw = handle.read() if limit is None else handle.read(limit + 1)
    cut = limit is not None and len(raw) > limit
    return raw[:limit].decode("utf-8", errors="replace"), cut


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
        found += [
            f"{directory}/{entry.name}/SKILL.md"
            for entry in base.iterdir()
            if entry.is_dir() and not entry.is_symlink()
        ]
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
        skills.append(
            Skill(
                name=name[:48],
                title=name[:80],
                description=fields.get("description", "")[:300],
                instructions=body or "(empty)",
                keywords=(*words, *folder.split("-")),
                source="project",
                origin=source,
            )
        )
    return skills


def project_rules(workspace_root: str | None) -> ProjectRules:
    """AGENT.md, AGENTS.md and .agent/rules/*.md, in that order, each read whole."""
    if not workspace_root:
        return ProjectRules()
    root = Path(workspace_root).resolve()
    rules_dir = root / RULES_DIR
    extra = []
    if rules_dir.is_dir() and not rules_dir.is_symlink():
        extra = sorted(f"{RULES_DIR}/{p.name}" for p in rules_dir.glob("*.md"))
    sections: list[str] = []
    sources: list[str] = []
    for source in (*RULE_FILES, *extra):
        loaded = _safe_text(root, source, None)
        if loaded is None or not loaded[0].strip():
            continue
        sections.append(f"[{source}]\n{loaded[0].strip()}")
        sources.append(source)
    return ProjectRules(tuple(sources), "\n\n".join(sections))
