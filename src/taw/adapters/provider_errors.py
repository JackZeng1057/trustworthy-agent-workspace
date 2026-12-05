"""Telling a provider that cannot be paid for from any other failure (design.md 9.64).

Each provider says it its own way; the markers are from their documented errors and from
what DeepSeek answered on 2026-12-01 ("Error code: 402 - Insufficient Balance"). A rate
limit (429 without a quota word) is not one of them: it passes in seconds, and the SDKs
already wait it out.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping

from taw.i18n import t

PAYMENT_REQUIRED = 402
_MARKERS = (
    "insufficient balance",  # DeepSeek 402, SiliconFlow
    "insufficient_balance",
    "insufficient_quota",  # OpenAI 429
    "exceeded your current quota",
    "exceeded_current_quota",  # Moonshot / Kimi
    "credit balance is too low",  # Anthropic 400
    "arrearage",  # Alibaba Bailian / DashScope 400
    "overdue-payment",
    "payment required",  # OpenRouter 402
    "余额不足",  # Zhipu GLM 1113, and others in Chinese
    "欠费",
    "额度已用完",
)


def out_of_credit(error: BaseException) -> bool:
    """The provider refused because the account has no balance or quota left."""
    if getattr(error, "status_code", None) == PAYMENT_REQUIRED:
        return True
    text = f"{error} {getattr(error, 'body', '') or ''}".lower()
    return any(marker in text for marker in _MARKERS)


# -- what kind of failure it was, and what follows from it (2026-12-02) ---------------------

UNAUTHORIZED = frozenset({401, 403})
REFUSED_REQUEST = frozenset({400, 413, 422})
NO_SUCH_MODEL = 404
TOO_MANY = 429
SERVER_ERROR = 500
# A model that is busy, slow, refused to this key (a relay often grants some models only),
# missing, or failing for an unknown reason sits out a while: the next task may work on
# another. A refused request is about this request, not the model, and a lost network
# fails every model alike, so neither benches it.
COOLS_DOWN = frozenset({"busy", "auth", "model", "other"})
_HINTS = {
    "credit": (
        "Out of balance or quota: top up and try again, or save another provider with"
        " taw provider add; TAW switches to it when the balance runs out.",
        "余额或额度用完了：充值后再试，或者用 taw provider add 存一个别的服务商，"
        "TAW 会在余额不足时自动换过去。",
    ),
    "auth": (
        "The provider refused the key: check it is typed right, not expired or deleted,"
        " and allowed to use this model.",
        "服务商拒绝了密钥：检查密钥有没有输错、过期、被删除，或者没有这个模型的权限。",
    ),
    "model": (
        "The provider has no such model: check the model name (taw provider show NAME),"
        " or use another model.",
        "服务商说没有这个模型：检查模型名（taw provider show 名称），或换一个模型。",
    ),
    "request": (
        "The provider would not take this request: the model may not support something in it"
        " (an image, a PDF), or it is too long. Try another model or drop the attachment.",
        "服务商不接受这次请求：可能是这个模型不支持某项内容（如图片、PDF），或内容太长。"
        "换个模型或去掉附件再试。",
    ),
    "network": (
        "Cannot reach the provider after about a minute of retries: check the network or"
        " proxy, then continue from where it stopped.",
        "连不上服务商，已经等了约一分钟并重试过：检查网络或代理后，从断点继续。",
    ),
    "busy": (
        "The provider is busy, rate-limiting or failing: try again shortly; for the next"
        " 5 minutes TAW prefers other models.",
        "服务商繁忙、限流或出错：过一会儿再试；TAW 接下来 5 分钟会尽量用别的模型。",
    ),
}


class _InLanguage(Mapping[str, str]):
    """What to do about each kind of failure, read in the current language (design.md 9.74)."""

    def __init__(self, pairs: dict[str, tuple[str, str]]) -> None:
        self._pairs = pairs

    def __getitem__(self, kind: str) -> str:
        return t(*self._pairs[kind])

    def __iter__(self) -> Iterator[str]:
        return iter(self._pairs)

    def __len__(self) -> int:
        return len(self._pairs)


HINTS: Mapping[str, str] = _InLanguage(_HINTS)


def network_failure(error: BaseException) -> bool:
    """A connection that failed or broke, not a provider's refusal or the call's deadline."""
    if isinstance(error, TimeoutError):  # the whole call ran past its deadline (9.40)
        return False
    names = {cls.__name__ for cls in type(error).__mro__}
    # openai/anthropic APIConnectionError (and their APITimeoutError), httpx TransportError
    return bool(names & {"APIConnectionError", "TransportError"}) or isinstance(
        error, ConnectionError
    )


def failure_kind(error: BaseException) -> str:
    """credit, auth, model, request, network, busy or other: what the person can do differs."""
    if out_of_credit(error):
        return "credit"
    if network_failure(error):
        return "network"
    status = getattr(error, "status_code", None)
    if (
        isinstance(error, TimeoutError)
        or status == TOO_MANY
        or (isinstance(status, int) and status >= SERVER_ERROR)
    ):
        return "busy"
    by_status = {
        **dict.fromkeys(UNAUTHORIZED, "auth"),
        NO_SUCH_MODEL: "model",
        **dict.fromkeys(REFUSED_REQUEST, "request"),
    }
    return by_status.get(status, "other") if isinstance(status, int) else "other"
