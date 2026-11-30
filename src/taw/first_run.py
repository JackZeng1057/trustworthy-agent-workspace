"""What to tell someone whose model is not set up yet, instead of a traceback."""

from __future__ import annotations

from taw.adapters.config import ProviderConfigError

_SETUP = """\
还没配置好模型：{problem}
任选一种方式配好再运行：
  1. 存成服务商档案（推荐，输入密钥时不显示）：
       taw provider add deepseek --base-url https://api.deepseek.com --model deepseek-flash
       taw provider use deepseek
  2. 或者设环境变量：
       export TAW_PROVIDER_BASE_URL=https://api.deepseek.com \\
              TAW_API_KEY=你的密钥 TAW_MODEL=deepseek-flash
本机模型（Ollama、LM Studio）不需要密钥：设 TAW_MODEL_PROTOCOL=ollama（或 lmstudio）和 TAW_MODEL。
配好后可以先跑 taw probe 检查这家服务能不能用。"""


def explain(error: ProviderConfigError) -> str:
    """The problem in one line, then the two ways to set a model up."""
    return _SETUP.format(problem=error)
