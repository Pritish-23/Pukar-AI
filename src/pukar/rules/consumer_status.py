"""Consumer-status check (build plan, section 3.3).

Legal basis: Section 2(7), Consumer Protection Act, 2019 (the definition of
"consumer"), including its explanation on self-employment livelihood. The
pointers cited in each result come from ``config/legal/consumer_status.yaml``.

This rule does NOT decide the law. Whether a purchase was commercial, or falls
inside the livelihood explanation, depends on the facts and is for the
Commission. The rule therefore returns OK only when the user's answers clearly
point to personal use, and NEEDS_REVIEW (with a question to ask) for anything
commercial, livelihood-related, contradictory or unknown.

Only PROVIDED answers are used; MISSING or UNCERTAIN answers count as "not
answered". This module reads no files, never reads the clock and prints nothing.
"""

from typing import Final, TypeVar

from pukar.config_loader import ConsumerStatusConfig
from pukar.rules.types import EvidenceValue, RuleResult
from pukar.schema.case import Case, Tracked
from pukar.schema.common import FieldStatus, Purpose, Status

RULE_NAME: Final = "consumer_status"

PERSONAL_PURPOSE: Final = "PERSONAL_PURPOSE"
COMMERCIAL_PURPOSE: Final = "COMMERCIAL_PURPOSE"
COMMERCIAL_WITH_LIVELIHOOD_CLAIM: Final = "COMMERCIAL_WITH_LIVELIHOOD_CLAIM"
LIVELIHOOD_USE: Final = "LIVELIHOOD_USE"
CONFLICTING_PURPOSE_ANSWERS: Final = "CONFLICTING_PURPOSE_ANSWERS"
PURPOSE_UNCLEAR: Final = "PURPOSE_UNCLEAR"

FOLLOW_UP_QUESTION_KEY: Final = "follow_up_question"

# Every STATUS/REASON_CODE this rule can return (used by the actions.yaml
# coverage test in Step 1.14).
CONSUMER_STATUS_RESULT_KEYS: Final[tuple[str, ...]] = (
    f"{Status.OK.value}/{PERSONAL_PURPOSE}",
    f"{Status.NEEDS_REVIEW.value}/{COMMERCIAL_PURPOSE}",
    f"{Status.NEEDS_REVIEW.value}/{COMMERCIAL_WITH_LIVELIHOOD_CLAIM}",
    f"{Status.NEEDS_REVIEW.value}/{LIVELIHOOD_USE}",
    f"{Status.NEEDS_REVIEW.value}/{CONFLICTING_PURPOSE_ANSWERS}",
    f"{Status.NEEDS_REVIEW.value}/{PURPOSE_UNCLEAR}",
)

T = TypeVar("T")


def _provided(field: Tracked[T]) -> T | None:
    """Return the value only if the field is PROVIDED; otherwise None."""
    if field.status is FieldStatus.PROVIDED:
        return field.value
    return None


def _needs_review(
    config: ConsumerStatusConfig,
    reason_code: str,
    message: str,
    question: str,
    evidence: dict[str, EvidenceValue],
) -> RuleResult:
    return RuleResult(
        rule=RULE_NAME,
        status=Status.NEEDS_REVIEW,
        reason_code=reason_code,
        message=message,
        evidence={**evidence, FOLLOW_UP_QUESTION_KEY: question},
        legal_basis=config.legal_basis,
    )


def check_consumer_status(case: Case, config: ConsumerStatusConfig) -> RuleResult:
    """Check whether the stated purpose raises a question about consumer status.

    Args:
        case: The structured case; uses ``case.context`` (purpose, resale flag,
            livelihood flag).
        config: Legal pointers from ``consumer_status.yaml``.

    Returns:
        ``OK`` / ``PERSONAL_PURPOSE`` when the answers clearly say personal use,
        otherwise ``NEEDS_REVIEW`` with a reason code and a follow-up question in
        ``evidence["follow_up_question"]``. ``next_actions`` is left empty for the
        engine to fill from actions.yaml.
    """
    context = case.context
    purpose = _provided(context.purpose)
    resale = _provided(context.bought_for_resale)
    livelihood_flag = _provided(context.used_for_livelihood)

    evidence: dict[str, EvidenceValue] = {"purpose_status": context.purpose.status.value}
    if purpose is not None:
        evidence["purpose"] = purpose.value
    if resale is not None:
        evidence["bought_for_resale"] = resale
    if livelihood_flag is not None:
        evidence["used_for_livelihood"] = livelihood_flag

    if purpose is Purpose.PERSONAL and (resale is True or livelihood_flag is True):
        return _needs_review(
            config,
            CONFLICTING_PURPOSE_ANSWERS,
            "Two of your answers do not match: you said the purchase was for personal use, "
            "but also that it was bought for resale or to earn a livelihood. The definition "
            "of 'consumer' depends on the purpose, so this needs to be cleared up.",
            "Was it bought only for your own or your family's use, or was it also meant "
            "for resale or for your work?",
            evidence,
        )

    commercial = purpose is Purpose.COMMERCIAL or resale is True
    livelihood = purpose is Purpose.LIVELIHOOD or livelihood_flag is True

    if commercial and livelihood:
        return _needs_review(
            config,
            COMMERCIAL_WITH_LIVELIHOOD_CLAIM,
            "The Act's definition of 'consumer' leaves out goods or services obtained for "
            "resale or a commercial purpose, but it treats use exclusively for earning a "
            "livelihood through self-employment differently. Your answers touch both. Which "
            "one applies depends on the facts, so a professional should look at this before "
            "you rely on the complaint.",
            "Do you use it yourself to earn your living, and only for that? Or is it also "
            "used for resale or a larger business?",
            evidence,
        )

    if commercial:
        return _needs_review(
            config,
            COMMERCIAL_PURPOSE,
            "The Act's definition of 'consumer' leaves out goods or services obtained for "
            "resale or for a commercial purpose. Your answers suggest this purchase may be "
            "commercial. Whether it counts depends on the facts of your case, so a "
            "professional should look at this before you rely on the complaint.",
            "How was it used: did you buy it to resell it or for a business, or to use "
            "yourself to earn your living?",
            evidence,
        )

    if livelihood:
        return _needs_review(
            config,
            LIVELIHOOD_USE,
            "You said the purchase was made to earn your livelihood. The Act has a specific "
            "explanation for use exclusively for earning a livelihood through self-employment. "
            "Whether it applies to you depends on the facts, so a professional should confirm "
            "it. We cannot decide it for you.",
            "What work do you do to earn your living, and do you use this product or service "
            "yourself for that work?",
            evidence,
        )

    if purpose is Purpose.PERSONAL:
        return RuleResult(
            rule=RULE_NAME,
            status=Status.OK,
            reason_code=PERSONAL_PURPOSE,
            message=(
                "You said the purchase was for personal use, not for resale or business, so "
                "nothing about consumer status needs review. This is based only on your "
                "answers and is not a legal opinion."
            ),
            evidence=evidence,
            legal_basis=config.legal_basis,
        )

    return _needs_review(
        config,
        PURPOSE_UNCLEAR,
        "We do not yet know why the product or service was bought. The Act's definition of "
        "'consumer' depends on whether it was for personal use or for resale or a commercial "
        "purpose, so we need this answer.",
        "Did you buy this for your own or your family's use, for resale, or for use in a "
        "business or work?",
        evidence,
    )
