"""`taw probe [模型…]`: check the configured provider with real calls (design.md 5.8).

Prints one line per check and model; the exit code is 1 when a check failed and 2
when the settings cannot be read, so a script can stop before using a broken
provider. See `taw.models.probe` for what is checked and what it costs.
"""

from __future__ import annotations

from unicodedata import east_asian_width
from urllib.parse import urlsplit

from taw.adapters.config import ProviderConfig, load_provider_config
from taw.i18n import t
from taw.models.probe import ModelReport, Verdict, probe_model
from taw.models.setup import from_config

MARK: dict[Verdict, str] = {"ok": "✓", "warn": "!", "fail": "✗", "skip": "-", "note": "·"}
# Endpoints run by the model makers themselves; anything else is a third party.
OFFICIAL_HOSTS = frozenset(
    {
        "api.deepseek.com",
        "api.openai.com",
        "api.anthropic.com",
        "api.moonshot.cn",
        "open.bigmodel.cn",
        "dashscope.aliyuncs.com",
        "generativelanguage.googleapis.com",
        "api.mistral.ai",
        "api.x.ai",
    }
)


def probe(argv: list[str]) -> int:
    try:
        config = load_provider_config()
        fabric = from_config(config, None)
    except ValueError as error:
        print(t(f"✗ Cannot read the model settings: {error}", f"✗ 读不了模型设置：{error}"))
        return 2
    models = argv or [m for m in config.models if m in fabric.model_ids()] or fabric.model_ids()
    unknown = [m for m in models if m not in fabric.model_ids()]
    if unknown:
        sep = t(", ", "、")
        missing, have = sep.join(unknown), sep.join(fabric.model_ids())
        print(
            t(
                f"✗ Not in TAW_MODELS: {missing} (listed: {have})",
                f"✗ 不在 TAW_MODELS 里：{missing}（现有：{have}）",
            )
        )
        return 2
    print(where(config))
    print(
        t(
            f"Calling {len(models)} model(s) for real: about 6 calls and 10k input tokens each.\n",
            f"将真实调用 {len(models)} 个模型，每个约 6 次、约 1 万输入 token。\n",
        )
    )
    reports = []
    for model in models:
        print(t(f"{model} (checking…)", f"{model}（检查中…）"), flush=True)
        report = probe_model(fabric.adapter(model), config)
        show(report)
        reports.append(report)
    return summary(reports)


def where(config: ProviderConfig) -> str:
    host = urlsplit(config.base_url).hostname or config.base_url
    if config.local:
        kind = t("this machine: data stays on this computer", "本机，数据不出这台电脑")
    elif host in OFFICIAL_HOSTS:
        kind = t("the model maker's own address", "模型厂商官方地址")
    else:
        kind = t(
            "a third party: your questions and the files the agent reads pass through it",
            "第三方地址：你的问题和 agent 读到的文件内容都会经过它",
        )
    return t(
        f"Address {host} ({kind}) · protocol {config.protocol}",
        f"地址 {host}（{kind}）· 协议 {config.protocol}",
    )


def show(report: ModelReport) -> None:
    for check in report.checks:
        print(f"  {MARK[check.verdict]} {padded(check.name, 12)} {check.detail}")
    print(
        t(
            f"  This model used {report.input_tokens:,} input tokens in all\n",
            f"  本模型共用输入 {report.input_tokens:,} token\n",
        )
    )


def padded(text: str, columns: int) -> str:
    """Pad to a width in terminal columns: a Chinese character takes two."""
    width = sum(2 if east_asian_width(ch) in "WF" else 1 for ch in text)
    return text + " " * max(columns - width, 0)


def summary(reports: list[ModelReport]) -> int:
    sep = t(", ", "、")
    broken = sep.join(r.model for r in reports if r.failed)
    if broken:
        print(
            t(
                f"Problems: {broken}. Until the ✗ items are fixed, tasks fail or cannot do"
                " their work.",
                f"有问题：{broken}。✗ 的项不修好，任务会失败或做不了事。",
            )
        )
        return 1
    warned = sep.join(r.model for r in reports if any(c.verdict == "warn" for c in r.checks))
    if warned:
        print(
            t(
                f"Usable, but {warned} have items marked !: cost or usage figures may be off;"
                " follow the notes.",
                f"能用，但 {warned} 有 ! 提示的项：费用或统计可能不准，按提示处理。",
            )
        )
    else:
        print(t("All passed.", "全部通过。"))
    return 0
