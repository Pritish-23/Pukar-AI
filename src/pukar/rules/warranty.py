"""Warranty-window check (build plan, section 3.3).

Compares dates only: was the problem first noticed inside or outside the
warranty window? This is NOT a legal finding. Warranty length is set by the
seller's or manufacturer's warranty (a contractual matter), so no statutory
period is applied and no legal config is needed.

Conventions (project decisions, tested):
* The window starts at the warranty start date if given, otherwise the purchase date.
* It ends at start + N months (``relativedelta``; 31 Jan + 1 month = 28 Feb).
* A problem first noticed ON the end date counts as inside the warranty.
The warranty card's own wording is what governs; the result always shows the
exact end date used.

Only PROVIDED values are used; MISSING or UNCERTAIN values count as not given.
This module reads no files, never reads the clock and prints nothing.
"""

from datetime import date
from typing import Final, TypeVar

from dateutil.relativedelta import relativedelta

from pukar.rules.consumer_status import FOLLOW_UP_QUESTION_KEY
from pukar.rules.types import EvidenceValue, RuleResult
from pukar.schema.case import Case, Tracked
from pukar.schema.common import FieldStatus, Status

RULE_NAME: Final = "warranty"

DEFECT_WITHIN_WARRANTY: Final = "DEFECT_WITHIN_WARRANTY"
DEFECT_OUTSIDE_WARRANTY: Final = "DEFECT_OUTSIDE_WARRANTY"
NO_WARRANTY: Final = "NO_WARRANTY"
MISSING_WARRANTY_MONTHS: Final = "MISSING_WARRANTY_MONTHS"
MISSING_WARRANTY_START: Final = "MISSING_WARRANTY_START"
MISSING_DEFECT_DATE: Final = "MISSING_DEFECT_DATE"
DEFECT_BEFORE_WARRANTY_START: Final = "DEFECT_BEFORE_WARRANTY_START"

# Every STATUS/REASON_CODE this rule can return (used by the actions.yaml
# coverage test in Step 1.14).
WARRANTY_RESULT_KEYS: Final[tuple[str, ...]] = (
    f"{Status.OK.value}/{DEFECT_WITHIN_WARRANTY}",
    f"{Status.FLAGGED.value}/{DEFECT_OUTSIDE_WARRANTY}",
    f"{Status.OK.value}/{NO_WARRANTY}",
    f"{Status.NEEDS_REVIEW.value}/{MISSING_WARRANTY_MONTHS}",
    f"{Status.NEEDS_REVIEW.value}/{MISSING_WARRANTY_START}",
    f"{Status.NEEDS_REVIEW.value}/{MISSING_DEFECT_DATE}",
    f"{Status.NEEDS_REVIEW.value}/{DEFECT_BEFORE_WARRANTY_START}",
)

SOURCE_WARRANTY_START: Final = "warranty start date"
SOURCE_PURCHASE_DATE: Final = "purchase date"

LEGAL_BASIS_NOTE: Final = (
    "Contractual warranty period as stated on the warranty card or invoice; "
    "no statutory period is applied by this check."
)
TERMS_UNAVAILABLE_NOTE: Final = (
    " You said the warranty terms are not available, so these dates rest on what you told "
    "us; please check them against the warranty card or invoice when you can."
)

T = TypeVar("T")


def _provided(field: Tracked[T]) -> T | None:
    """Return the value only if the field is PROVIDED; otherwise None."""
    if field.status is FieldStatus.PROVIDED:
        return field.value
    return None


def _fmt(value: date) -> str:
    return f"{value:%d %B %Y}"


def _days(count: int) -> str:
    return f"{count} day" if count == 1 else f"{count} days"


def _months(count: int) -> str:
    return f"{count} month" if count == 1 else f"{count} months"


def _result(
    status: Status,
    reason_code: str,
    message: str,
    evidence: dict[str, EvidenceValue],
) -> RuleResult:
    return RuleResult(
        rule=RULE_NAME,
        status=status,
        reason_code=reason_code,
        message=message,
        evidence=evidence,
        legal_basis=(LEGAL_BASIS_NOTE,),
    )


def _needs_review(
    reason_code: str,
    message: str,
    question: str,
    evidence: dict[str, EvidenceValue],
) -> RuleResult:
    return _result(
        Status.NEEDS_REVIEW,
        reason_code,
        message,
        {**evidence, FOLLOW_UP_QUESTION_KEY: question},
    )


def check_warranty(case: Case) -> RuleResult:
    """Check whether the problem was first noticed inside the warranty window.

    Args:
        case: The structured case; uses ``case.warranty`` (months, start date,
            terms available), ``case.purchase.date`` and
            ``case.defect_or_deficiency.first_noticed_date``.

    Returns:
        ``OK`` / ``DEFECT_WITHIN_WARRANTY``, ``FLAGGED`` / ``DEFECT_OUTSIDE_WARRANTY``,
        ``OK`` / ``NO_WARRANTY``, or ``NEEDS_REVIEW`` with a reason code and a
        follow-up question in ``evidence["follow_up_question"]``.
        ``next_actions`` is left empty for the engine to fill from actions.yaml.
    """
    months = _provided(case.warranty.months)
    terms_available = _provided(case.warranty.terms_available)
    explicit_start = _provided(case.warranty.start_date)
    purchase = _provided(case.purchase.date)
    defect = _provided(case.defect_or_deficiency.first_noticed_date)

    evidence: dict[str, EvidenceValue] = {}
    if months is not None:
        evidence["warranty_months"] = months
    if terms_available is not None:
        evidence["warranty_terms_available"] = terms_available

    if months is None or months < 0:
        return _needs_review(
            MISSING_WARRANTY_MONTHS,
            "We do not know how long the warranty is, so we cannot check whether the problem "
            "was noticed inside it. Please tell us the warranty period, for example from the "
            "warranty card or invoice.",
            "How long is the warranty, in months?",
            evidence,
        )

    if months == 0:
        return _result(
            Status.OK,
            NO_WARRANTY,
            "You said there is no warranty, so there is no warranty period to check.",
            evidence,
        )

    if explicit_start is not None:
        start, source = explicit_start, SOURCE_WARRANTY_START
    elif purchase is not None:
        start, source = purchase, SOURCE_PURCHASE_DATE
    else:
        return _needs_review(
            MISSING_WARRANTY_START,
            "We need a starting date for the warranty: either the date the warranty began or "
            "the date you bought the product.",
            "On what date did the warranty start, or when did you buy the product?",
            evidence,
        )
    evidence["warranty_start"] = start
    evidence["warranty_start_source"] = source

    if defect is None:
        return _needs_review(
            MISSING_DEFECT_DATE,
            "We do not know when you first noticed the problem, so we cannot check it "
            "against the warranty period.",
            "On what date did you first notice the problem?",
            evidence,
        )
    evidence["defect_date"] = defect

    if defect < start:
        return _needs_review(
            DEFECT_BEFORE_WARRANTY_START,
            f"The date you first noticed the problem ({_fmt(defect)}) is before the warranty "
            f"start ({_fmt(start)}, the {source}). That does not look right, so please check "
            "both dates.",
            "Please confirm the date you bought the product and the date you first noticed "
            "the problem.",
            evidence,
        )

    end = start + relativedelta(months=months)
    evidence["warranty_end"] = end
    terms_note = TERMS_UNAVAILABLE_NOTE if terms_available is False else ""
    window = f"Counting {_months(months)} from {_fmt(start)} (the {source})"

    if defect <= end:
        days_left = (end - defect).days
        evidence["days_left_in_warranty"] = days_left
        timing = "on its last day" if days_left == 0 else f"{_days(days_left)} before it ended"
        return _result(
            Status.OK,
            DEFECT_WITHIN_WARRANTY,
            f"The problem was first noticed on {_fmt(defect)}, inside the warranty period. "
            f"{window}, the warranty ran until {_fmt(end)}; the problem was noticed "
            f"{timing}.{terms_note}",
            evidence,
        )

    days_after = (defect - end).days
    evidence["days_after_warranty_end"] = days_after
    return _result(
        Status.FLAGGED,
        DEFECT_OUTSIDE_WARRANTY,
        f"The problem was first noticed on {_fmt(defect)}, outside the warranty period. "
        f"{window}, the warranty ended on {_fmt(end)}, {_days(days_after)} before the problem "
        "was noticed. Whether the warranty period affects your complaint is a question for a "
        f"professional.{terms_note}",
        evidence,
    )
