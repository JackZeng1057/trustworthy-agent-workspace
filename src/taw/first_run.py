"""What to tell someone whose model is not set up yet, or whose install lacks a part, instead of
a traceback."""

from __future__ import annotations

import platform

from taw.adapters.config import ProviderConfigError
from taw.adapters.provider_profiles import names
from taw.i18n import lang, t
from taw.runtime_settings import home_dir

_SETUP_EN = """\
{problem}
The quickest way (the key is not shown as you type; TAW works out whose key it is, picks a
model and switches to it when you press Enter):
  taw provider add
{variables}
Local models (Ollama, LM Studio) need no key: set TAW_MODEL_PROTOCOL=ollama
(or lmstudio) and TAW_MODEL.
Then: taw doctor checks the setup · taw probe checks that the provider works."""

_SETUP = """\
{problem}
最快的方式（输入密钥时不显示，自动认出是哪家、选好模型，回车就切换过去）：
  taw provider add
{variables}
本机模型（Ollama、LM Studio）不需要密钥：设 TAW_MODEL_PROTOCOL=ollama（或 lmstudio）和 TAW_MODEL。
配好后：taw doctor 看环境 · taw probe 检查这家服务能不能用。"""

_VARIABLES_EN = """\
Or set environment variables:
  export TAW_PROVIDER_BASE_URL=https://api.deepseek.com \\
         TAW_API_KEY=your-key TAW_MODEL=deepseek-flash"""

_VARIABLES = """\
也可以设环境变量：
  export TAW_PROVIDER_BASE_URL=https://api.deepseek.com \\
         TAW_API_KEY=你的密钥 TAW_MODEL=deepseek-flash"""

# Both Windows shells: a program cannot reliably tell which of the two started it.
_VARIABLES_WINDOWS_EN = """\
Or set environment variables, in PowerShell:
  $env:TAW_PROVIDER_BASE_URL="https://api.deepseek.com"
  $env:TAW_API_KEY="your-key"
  $env:TAW_MODEL="deepseek-flash"
or in Command Prompt:
  set TAW_PROVIDER_BASE_URL=https://api.deepseek.com
  set TAW_API_KEY=your-key
  set TAW_MODEL=deepseek-flash"""

_VARIABLES_WINDOWS = """\
也可以设环境变量。在 PowerShell 里：
  $env:TAW_PROVIDER_BASE_URL="https://api.deepseek.com"
  $env:TAW_API_KEY="你的密钥"
  $env:TAW_MODEL="deepseek-flash"
在命令提示符（cmd）里：
  set TAW_PROVIDER_BASE_URL=https://api.deepseek.com
  set TAW_API_KEY=你的密钥
  set TAW_MODEL=deepseek-flash"""

_MISSING = "Missing provider setting: "


def explain(error: ProviderConfigError) -> str:
    """The problem in one line, then the ways to set a model up."""
    problem = t(f"The model is not set up yet: {error}", f"还没配置好模型：{error}")
    if str(error).startswith(_MISSING):  # nothing set yet: the usual first run
        problem = t("No model is set up yet.", "还没配置模型。")
    if platform.system() == "Windows":
        variables = t(_VARIABLES_WINDOWS_EN, _VARIABLES_WINDOWS)
    else:
        variables = t(_VARIABLES_EN, _VARIABLES)
    return t(_SETUP_EN, _SETUP).format(problem=problem, variables=variables)


def unconfigured_doctor(error: ProviderConfigError) -> str:
    """`taw doctor` before a model is set up: what can be told without one (2026-12-03)."""
    saved = names()
    rows = [
        ("Python", f"{platform.python_version()} · {platform.system()} {platform.machine()}"),
        (
            t("Providers", "服务商档案"),
            t(", ", "、").join(saved) if saved else t("none yet", "还没有"),
        ),
        (t("Data folder", "数据目录"), str(home_dir())),
    ]
    lines = [t("Environment check (this machine only, offline):", "环境诊断（只查本机，不联网）：")]
    width = 10 if lang() == "zh" else 13
    lines += [f"  {label:<{width}} {value}" for label, value in rows]
    return "\n".join([*lines, "", explain(error)])


def missing_part(part: str) -> str:
    """The install has no terminal chat (`cli`) or no web page (`web`): how to add it."""
    if part == "cli":
        what = t("The terminal chat is not installed", "没有安装终端对话")
        rest = t(
            "Every other taw command (taw -p, taw provider, taw serve …) works without it.",
            "其他 taw 命令（taw -p、taw provider、taw serve 等）不装它也能用。",
        )
    else:
        what = t("The web page is not installed", "没有安装网页")
        rest = t(
            "The terminal works without it.",
            "终端不装它也能用。",
        )
    return t(
        f'{what}. Add it with:\n  pip install "taw[{part}]"    (or "taw[all]" for both)\n{rest}',
        f'{what}。这样装上：\n  pip install "taw[{part}]"    （或 "taw[all]" 两个都装）\n{rest}',
    )
