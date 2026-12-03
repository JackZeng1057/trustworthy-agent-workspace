"""What to tell someone whose model is not set up yet, instead of a traceback."""

from __future__ import annotations

import platform

from taw.adapters.config import ProviderConfigError
from taw.adapters.provider_profiles import names
from taw.runtime_settings import home_dir

_SETUP = """\
{problem}
最快的方式（输入密钥时不显示，自动认出是哪家、选好模型，回车就切换过去）：
  taw provider add
也可以设环境变量：
  export TAW_PROVIDER_BASE_URL=https://api.deepseek.com \\
         TAW_API_KEY=你的密钥 TAW_MODEL=deepseek-flash
本机模型（Ollama、LM Studio）不需要密钥：设 TAW_MODEL_PROTOCOL=ollama（或 lmstudio）和 TAW_MODEL。
配好后：taw doctor 看环境 · taw probe 检查这家服务能不能用。"""

_MISSING = "Missing provider setting: "


def explain(error: ProviderConfigError) -> str:
    """The problem in one line, then the ways to set a model up."""
    problem = f"还没配置好模型：{error}"
    if str(error).startswith(_MISSING):  # nothing set yet: the usual first run
        problem = "还没配置模型。"
    return _SETUP.format(problem=problem)


def unconfigured_doctor(error: ProviderConfigError) -> str:
    """`taw doctor` before a model is set up: what can be told without one (2026-12-03)."""
    saved = names()
    rows = [
        ("Python", f"{platform.python_version()} · {platform.system()} {platform.machine()}"),
        ("服务商档案", "、".join(saved) if saved else "还没有"),
        ("数据目录", str(home_dir())),
    ]
    lines = ["环境诊断（只查本机，不联网）："]
    lines += [f"  {label:<10} {value}" for label, value in rows]
    return "\n".join([*lines, "", explain(error)])
