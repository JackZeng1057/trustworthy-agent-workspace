"""`taw enterprise pack new | check | add | list | remove` (agent.md 5.22.4).

`new` and `check` work offline on a file and register nothing; `add` and `remove`
need enterprise features and `pack:register`, and are recorded like every decision.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from pydantic import ValidationError

from taw_py.adapters.industry_store import read_manifest
from taw_py.domain.industry import (
    INDUSTRY,
    PACK_ID,
    IndustryPack,
    evaluate,
    pack_hash,
    parse,
    starter,
)
from taw_py.enterprise.packs import IndustryPacks, PackRefused
from taw_py.enterprise.service import EnterpriseDenied
from taw_py.runtime import open_runtime

USAGE = ("taw enterprise pack new 包id --industry 行业 | check 文件 [--seal] | add 文件 | list"
         " | remove 包id")  # fmt: skip


def pack(argv: list[str]) -> int:
    command, rest = (argv[0], argv[1:]) if argv else ("list", [])
    try:
        if command == "new" and len(rest) == 3 and rest[1] == "--industry":
            return _new(rest[0], rest[2])
        if command == "check" and rest and rest[1:] in ([], ["--seal"]):
            return _check(Path(rest[0]).expanduser(), seal=bool(rest[1:]))
        if (command in {"add", "remove"} and len(rest) == 1) or (command == "list" and not rest):
            return _registry(command, rest)
    except EnterpriseDenied:
        raise  # reported by `taw` itself, exit code 1
    except (PackRefused, ValidationError, ValueError, OSError) as error:
        print(f"没有通过：{_reason(error)}", file=sys.stderr)
        return 1
    print(f"usage: {USAGE}", file=sys.stderr)
    return 2


def _reason(error: Exception) -> str:
    if isinstance(error, ValidationError):
        first = error.errors()[0]
        return f"{'.'.join(str(p) for p in first['loc'])}: {first['msg']}"
    return str(error)


def _new(pack_id: str, industry: str) -> int:
    if not re.match(PACK_ID, pack_id) or not re.match(INDUSTRY, industry):
        print("包 id 用小写字母、数字和连字符（2–32 位）；行业用小写字母开头。", file=sys.stderr)
        return 2
    print(json.dumps(starter(pack_id, industry), ensure_ascii=False, indent=2))
    return 0


def _check(path: Path, *, seal: bool) -> int:
    manifest = read_manifest(path)
    if seal:
        manifest["content_hash"] = pack_hash(manifest)
        path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("已重算哈希并写回。")
    found = parse(manifest)
    _describe(found)
    print("检查通过（只检查文件本身；登记时还要看权限和组织策略）。")
    return 0


def _describe(found: IndustryPack) -> None:
    print(f"{found.id} {found.version} · 行业 {found.industry} · {found.title}"
          f"（负责人 {found.owner}）")  # fmt: skip
    print(f"  密级 {'、'.join(found.data_classifications)}；"
          f"需要权限 {'、'.join(found.required_permissions) or '无'}")  # fmt: skip
    for skill in found.skills:
        print(f"  技能 {skill.name}：{skill.title}")
    for template in found.eval_templates:
        _passed, held, failed = evaluate(template)
        print(f"  评测 {template.id}：{held} 条成立，{failed} 条不成立")


def _registry(command: str, rest: list[str]) -> int:
    runtime = open_runtime()
    try:
        packs = runtime.industry
        if packs is None:
            print("行业包只在企业模式下可用（先建 ~/.taw-py/enterprise.json）。", file=sys.stderr)
            return 2
        if command == "list":
            return _list(packs, {p.id: on for p, on in runtime.skills.packs()})
        if command == "remove":
            done = packs.remove(rest[0], runtime.actor)
            print("已移除。" if done else f"没有登记 {rest[0]}。")
            return 0 if done else 1
        found = packs.register(read_manifest(Path(rest[0]).expanduser()), runtime.actor)
    finally:
        runtime.close()
    _describe(found)
    print("已登记。以后的任务会按问题从这个包里挑技能（/skills 或技能页可停用）。")
    return 0


def _list(packs: IndustryPacks, switches: dict[str, bool]) -> int:
    entries = packs.listing()
    if not entries:
        print("还没有登记行业包。")
    for entry in entries:
        found = entry.pack
        if found is None or entry.problem:
            label = f"{found.id} {found.version}" if found else entry.name
            print(f"  ✕ {label}  没有生效：{entry.problem}")
            continue
        state = "●" if switches.get(found.id, True) else "○ 已停用"
        names = "、".join(s.title for s in found.skills)
        print(f"  {state} {found.id} {found.version}  {found.industry} · {found.title}：{names}")
    return 0
