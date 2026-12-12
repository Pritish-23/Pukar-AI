"""Parallel-proceedings check (build plan, section 3.3).

Flags a matter that the user says is already pending elsewhere. It reports what
the user answered and does not decide what a pending matter means in law: that
question goes to a professional.

An unanswered or unclear reply is never read as "no". The answer comes from
``case.context.other_proceedings``. This module reads no files, never reads the
clock and prints nothing.
"""

from typing import Final

from pukar.rules.consumer_status import FOLLOW_UP_QUESTION_KEY
from pukar.rules.types import EvidenceValue, RuleResult
from pukar.schema.case import Case
from pukar.schema.common import FieldStatus, Status

RULE_NAME: Final = "parallel_proceedings"

NO_OTHER_PROCEEDINGS: Final = "NO_OTHER_PROCEEDINGS"
OTHER_PROCEEDINGS_PENDING: Final = "OTHER_PROCEEDINGS_PENDING"
PROCEEDINGS_NOT_ASKED: Final = "PROCEEDINGS_NOT_ASKED"
PROCEEDINGS_UNCLEAR: Final = "PROCEEDINGS_UNCLEAR"

# Every STATUS/REASON_CODE this rule can return (used by the actions.yaml
# coverage test in Step 1.14).
PARALLEL_RESULT_KEYS: Final[tuple[str, ...]] = (
    f"{Status.OK.value}/{NO_OTHER_PROCEEDINGS}",
    f"{Status.FLAGGED.value}/{OTHER_PROCEEDINGS_PENDING}",
    f"{Status.NEEDS_REVIEW.value}/{PROCEEDINGS_NOT_ASKED}",
    f"{Status.NEEDS_REVIEW.value}/{PROCEEDINGS_UNCLEAR}",
)

LEGAL_BASIS_NOTE: Final = (
    "Screening question based on your own answer; it does not decide whether another "
    "proceeding affects a consumer complaint."
)

QUESTION: Final = (
    "Is any case about this same problem already pending in a court, a consumer commission, "
    "arbitration or a similar forum? A complaint made only to the company or to a helpline "
    "does not count here."
)


def _result(
    status: Status, reason_code: str, message: str, evidence: dict[str, EvidenceValue]
) -> RuleResult:
    if status is Status.NEEDS_REVIEW:
        evidence = {**evidence, FOLLOW_UP_QUESTION_KEY: QUESTION}
    return RuleResult(
        rule=RULE_NAME,
        status=status,
        reason_code=reason_code,
        message=message,
        evidence=evidence,
        legal_basis=(LEGAL_BASIS_NOTE,),
    )


def check_parallel_proceedings(case: Case) -> RuleResult:
    """Check whether the same matter is said to be pending elsewhere.

    Args:
        case: The structured case; only ``case.context.other_proceedings`` is used.

    Returns:
        ``FLAGGED`` when the user says a matter is pending, ``OK`` when the user
        says none is, and ``NEEDS_REVIEW`` when the question was not answered or
        the answer is unclear. ``next_actions`` is left empty for the engine.
    """
    answer = case.context.other_proceedings
    evidence: dict[str, EvidenceValue] = {"answer_status": answer.status.value}

    if answer.status is FieldStatus.MISSING:
        return _result(
            Status.NEEDS_REVIEW,
            PROCEEDINGS_NOT_ASKED,
            "We do not yet know whether a case about this problem is pending anywhere else.",
            evidence,
        )
    if answer.status is FieldStatus.UNCERTAIN:
        return _result(
            Status.NEEDS_REVIEW,
            PROCEEDINGS_UNCLEAR,
            "It is not clear from your answer whether a case about this problem is pending "
            "anywhere else.",
            evidence,
        )

    evidence["other_proceedings_pending"] = bool(answer.value)
    if answer.value:
        return _result(
            Status.FLAGGED,
            OTHER_PROCEEDINGS_PENDING,
            "You said a case about this problem is already pending elsewhere. Before filing "
            "a consumer complaint, show the papers of that case to a professional and ask "
            "how it affects what you can file.",
            evidence,
        )
    return _result(
        Status.OK,
        NO_OTHER_PROCEEDINGS,
        "You said no case about this problem is pending elsewhere. This is based only on "
        "your answer and has not been checked.",
        evidence,
    )