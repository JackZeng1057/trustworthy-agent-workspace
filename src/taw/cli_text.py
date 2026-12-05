"""The subcommand list shown under `taw --help`, in English and Chinese (design.md 9.74)."""

from __future__ import annotations

from taw.i18n import t


def usage() -> str:
    """The subcommand list under `taw --help`, in the current language (design.md 9.74)."""
    return t(USAGE_EN, USAGE_ZH)


USAGE_EN = """subcommands (task, artifact and change ids may be shortened):
  conversation  taw · taw -c (continue the latest chat) · taw -p QUESTION · taw --resume TASK
  setup         taw init · taw doctor · taw probe [MODEL…] · taw config [show] · taw serve
                taw version · taw lang [en|zh] · --lang en|zh (any command, this run only)
  tasks         taw task list [COUNT] | show TASK | run QUESTION… | resume TASK · taw ask QUESTION…
                taw artifact show ARTIFACT
                taw capsule pack TASK [PATH] | verify PATH | rerun MODEL PATH
  file changes  taw action list | show | approve | reject | rollback ID
  models, tools taw models [list] · taw tools [list]
                taw provider [list] | add | detect | save | use | show | remove NAME
                taw -p QUESTION --provider NAME · taw probe --provider NAME (this run only)
                taw mcp [status] | add | add-readonly | remove
  memory        taw memory list | add | approve | reject | forget
  skills        taw skills [list] | yes | no | undo | on | off · taw packs [list]
                taw instructions · taw files [FILTER]
  controlled    taw executor [status] · taw shell run [--workspace PATH] COMMAND [ARG…]
                taw browser [status] · taw browser check URL '[ACTION…]'
                taw agents [status] · taw agents run "TASK A | TASK B"
                taw media inspect FILE
  enterprise    taw enterprise status | decide PERMISSION [RESOURCE] | token
                taw enterprise audit export ABSOLUTE_PATH [--since DATE] | verify PATH
"""
USAGE_ZH = """subcommands（任务、存档和改动编号可以只写开头几位）:
  conversation  taw · taw -c（接着最近的对话）· taw -p 问题 · taw --resume 任务
  setup         taw init · taw doctor · taw probe [模型…] · taw config [show] · taw serve
                taw version · taw lang [en|zh] · --lang en|zh（任何命令都可加，只对这一次生效）
  tasks         taw task list [数量] | show 任务 | run 问题… | resume 任务 · taw ask 问题…
                taw artifact show 存档
                taw capsule pack 任务 [路径] | verify 路径 | rerun 模型 路径
  file changes  taw action list | show | approve | reject | rollback 编号
  models, tools taw models [list] · taw tools [list]
                taw provider [list] | add | detect | save | use | show | remove 名称
                taw -p 问题 --provider 名称 · taw probe --provider 名称（只对这一次生效）
                taw mcp [status] | add | add-readonly | remove
  memory        taw memory list | add | approve | reject | forget
  skills        taw skills [list] | yes | no | undo | on | off · taw packs [list]
                taw instructions · taw files [筛选]
  controlled    taw executor [status] · taw shell run [--workspace 路径] 命令 [参数…]
                taw browser [status] · taw browser check 网址 '[动作…]'
                taw agents [status] · taw agents run "任务甲 | 任务乙"
                taw media inspect 文件
  enterprise    taw enterprise status | decide 权限 [资源] | token
                taw enterprise audit export 绝对路径 [--since 日期] | verify 路径
"""
