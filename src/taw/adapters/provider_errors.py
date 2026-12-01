"""Telling a provider that cannot be paid for from any other failure (design.md 9.64).

Each provider says it its own way; the markers are from their documented errors and from
what DeepSeek answered on 2026-12-01 ("Error code: 402 - Insufficient Balance"). A rate
limit (429 without a quota word) is not one of them: it passes in seconds, and the SDKs
already wait it out.
"""

from __future__ import annotations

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
