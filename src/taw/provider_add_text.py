"""What `taw provider add` and `taw provider detect` say, in English and Chinese (9.74).

Kept apart from `provider_add.py` so its flow stays readable; `say(key, **values)` gives the
text in the current language with the values filled in.
"""

from __future__ import annotations

from typing import Any

from taw.i18n import t

TEXTS: dict[str, tuple[str, str]] = {
    "gave_up": (
        "No input for {minutes} minutes; stopped, nothing saved.",
        "{minutes} 分钟没有输入，已退出，什么都没保存。",
    ),
    "key_prompt": ("API key (not shown as you type): ", "API Key（输入时不显示）："),
    "unknown": ("Cannot tell whose key this is.", "认不出这个密钥是哪家的。"),
    "belongs": ("By its format the key belongs to: {labels}", "密钥格式表明它属于：{labels}"),
    "may_belong": ("By its format it may belong to: {labels}", "按格式，它可能属于：{labels}"),
    "not_checked": (
        "Not checked. You can give --base-url and --model instead.",
        "没有核对。可以用 --base-url 和 --model 直接写明。",
    ),
    "none_took": (
        "None of these accepted the key (wrong, expired, or another provider's).",
        "这几家都没认这个密钥（密钥错了、过期了，或者属于别的服务商）。",
    ),
    "agree": (
        "To find out whose it is, the key goes to these official addresses (only the free"
        " model-list call, stopping at the first that knows it):",
        "要确认是哪家，需要把这个密钥发到下面这些官方地址（只调用免费的模型列表接口，认出来就停）：",
    ),
    "needs_yes": (
        "Outside a terminal, add --yes to check.",
        "不在终端里运行时，要加 --yes 才会核对。",
    ),
    "go_on": ("Go on? y continues / anything else cancels › ", "继续吗？y 继续 / 其他取消 › "),
    "no_list": (
        "No model list came back; name the default model with --model.",
        "没拿到模型列表，请用 --model 写明默认模型。",
    ),
    "more": (" and {n} in all", " 等 {n} 个"),
    "usable": ("Models this key can use: {listed}{more}", "这个密钥能用的模型：{listed}{more}"),
    "default": (
        "Default model: {model} (to change it: taw provider add SAME-NAME --model NAME)",
        "默认模型：{model}（换一个：taw provider add 同名 --model 名称）",
    ),
    "mismatch": (
        "Note: this key looks like {maker}'s, but the address is {label}'s.",
        "注意：这个密钥看起来是 {maker} 的，地址却是 {label} 的。",
    ),
    "need_model": (
        "--model is needed with --base-url",
        "写了 --base-url 时也要写 --model",
    ),
    "not_made": ("Not created: {error}", "没建成：{error}"),
    "made": ("Created profile {name}: {path}", "已建档案 {name}：{path}"),
    "refused": (
        "This address refused the key ({status}): wrong, expired, or not theirs. Not saved.",
        "这个地址拒绝了密钥（{status}）：密钥错了、过期了，或者不是这家的。没有保存。",
    ),
    "passed": (
        "Key checked: this address accepted it and shows {n} models.",
        "密钥核对通过：这个地址认了它，能看到 {n} 个模型。",
    ),
    "not_listed": (
        "Note: {model} is not in the model list; check the name.",
        "注意：模型列表里没有 {model}，请确认名字没写错。",
    ),
    "unchecked": (
        "Could not check the key (the address is unreachable or lists no models);"
        " saved anyway, and taw probe can check it later.",
        "没能核对密钥（地址连不上，或者它不提供模型列表）；先保存，之后可以用 taw probe 检查。",
    ),
    "by_hand": (
        "You can give the address and model with --base-url and --model.",
        "可以用 --base-url 和 --model 直接写明地址和模型。",
    ),
    "pick": (
        "Or choose the provider yourself (the key goes only to the one you choose):",
        "也可以直接选是哪家（只把密钥发给选中的那一家核对）：",
    ),
    "number": ("Number (Enter cancels) › ", "编号（回车取消）› "),
    "cancelled": ("Cancelled, nothing saved.", "已取消，什么都没保存。"),
    "rejected_by": (
        "{label} did not accept the key. Check it here: {page}",
        "{label} 没认这个密钥。去这里看看密钥对不对：{page}",
    ),
    "later": ("To use it later: taw provider use {name}", "之后要用它：taw provider use {name}"),
    "switch_now": (
        "Switch to {name} now? Enter switches / n not yet › ",
        "现在就切换到 {name} 吗？回车=切换 / n=先不切 › ",
    ),
    "no_answer": ("No answer, not switching. ", "没有回答，先不切换。"),
    "not_yet": ("Not switching. ", "先不切换。"),
    "not_switched": (
        "The profile is made, but switching failed: {error}",
        "档案建好了，但没切换成：{error}",
    ),
    "switched": (
        "Switched to {name}, default model {model}. The next task uses it.",
        "已切换到 {name}，默认模型 {model}。下一个任务就用它。",
    ),
    "fixed": (
        "Note: these are fixed by environment variables, so the profile cannot change them: {keys}",
        "注意：这些设置被环境变量固定，档案改不了它们：{keys}",
    ),
    "is": ("Belongs to: {labels}", "属于：{labels}"),
    "may_be": ("May belong to: {labels}", "可能属于：{labels}"),
    "add_check": (
        "Add --check to ask these providers and list the models it can use.",
        "加 --check 可以到这些服务商核对并列出能用的模型。",
    ),
    "found": ("It is {label}: {url} ({n} models)", "是 {label}：{url}（{n} 个模型）"),
    # argparse help
    "add_about": (
        "Create a provider profile; with only a key, work out whose it is",
        "新建一个服务商档案；只给密钥时自动识别是哪家",
    ),
    "h_name": (
        "profile name; defaults to the recognised provider",
        "档案名；不写就用认出的服务商名",
    ),
    "h_base": ("leave out to recognise it from the key", "不写就按密钥自动识别"),
    "h_model": (
        "default model; leave out to pick from the ones this key can use",
        "默认模型；不写就从这个密钥能用的模型里选",
    ),
    "h_models": ("every model to use, comma-separated", "可用的全部模型，逗号分隔"),
    "h_context": ("context limit in tokens", "上下文上限 token 数"),
    "h_yes": (
        "agree to send the key to the candidate providers to check it",
        "同意把密钥发给候选服务商核对",
    ),
    "h_use": ("switch to it once made, without asking", "建好后直接切换过去，不再问"),
    "h_no_use": ("only make the profile, do not switch", "只建档案，不切换"),
    "detect_about": ("Tell whose a key is (nothing saved)", "看一个密钥是哪家的（不保存）"),
    "h_check": (
        "ask the candidate providers and list the models it can use",
        "到候选服务商核对，并列出能用的模型",
    ),
}


def say(key: str, **values: Any) -> str:
    """The text for `key` in the current language, with `values` filled in."""
    return t(*TEXTS[key]).format(**values)


def listed(items: list[str]) -> str:
    """Names joined the way the current language lists them."""
    return t(", ", "、").join(items)
