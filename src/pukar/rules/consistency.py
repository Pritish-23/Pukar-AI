"""Consistency check (build plan, section 3.3).

Flags details that contradict each other: a problem noticed before the purchase,
a refusal dated before the problem, a reply dated before the complaint it
answers, a date after the case's reference date, or a refund demand above the
amount paid. It compares the case's own facts only, so no legal config is
needed, and it checks that facts FIT TOGETHER, not that they are true or who is
right.

Only PROVIDED values are compared; MISSING or UNCERTAIN values are skipped (the
completeness rule asks for those). Dates are flagged only when strictly out of
order, so same-day dates are fine. The reference date comes from
``case.meta.reference_date``; the clock is never read. This module reads no
files and prints nothing.

``find_inconsistencies`` is public so the voice slot manager (Phase 8) can reuse it.
"""

from datetime import date
from typing import Final, NamedTuple

from pukar.rules.consumer_status import FOLLOW_UP_QUESTION_KEY
from pukar.rules.jurisdiction import format_rupees
from pukar.rules.types import EvidenceValue, RuleResult
from pukar.schema.case import Case, Tracked
from pukar.schema.common import FieldStatus, Relief, Status

RULE_NAME: Final = "consistency"

CONSISTENT: Final = "CONSISTENT"
INCONSISTENCIES_FOUND: Final = "INCONSISTENCIES_FOUND"

# Every STATUS/REASON_CODE this rule can return (used by the actions.yaml
# coverage test in Step 1.14).
CONSISTENCY_RESULT_KEYS: Final[tuple[str, ...]] = (
    f"{Status.OK.value}/{CONSISTENT}",
    f"{Status.FLAGGED.value}/{INCONSISTENCIES_FOUND}",
)

# Codes of the individual findings listed in the evidence.
FUTURE_DATE: Final = "FUTURE_DATE"
DEFECT_BEFORE_PURCHASE: Final = "DEFECT_BEFORE_PURCHASE"
REFUSAL_BEFORE_PURCHASE: Final = "REFUSAL_BEFORE_PURCHASE"
REFUSAL_BEFORE_DEFECT: Final = "REFUSAL_BEFORE_DEFECT"
PRIOR_COMPLAINT_BEFORE_PURCHASE: Final = "PRIOR_COMPLAINT_BEFORE_PURCHASE"
PRIOR_COMPLAINT_BEFORE_DEFECT: Final = "PRIOR_COMPLAINT_BEFORE_DEFECT"
RESPONSE_BEFORE_COMPLAINT: Final = "RESPONSE_BEFORE_COMPLAINT"
REFUND_ABOVE_PAID: Final = "REFUND_ABOVE_PAID"

CONSISTENCY_FINDING_CODES: Final[tuple[str, ...]] = (
    FUTURE_DATE,
    DEFECT_BEFORE_PURCHASE,
    REFUSAL_BEFORE_PURCHASE,
    REFUSAL_BEFORE_DEFECT,
    PRIOR_COMPLAINT_BEFORE_PURCHASE,
    PRIOR_COMPLAINT_BEFORE_DEFECT,
    RESPONSE_BEFORE_COMPLAINT,
    REFUND_ABOVE_PAID,
)

LEGAL_BASIS_NOTE: Final = (
    "Internal check that the details you gave fit together; not a legal test, and it does "
    "not judge whether they are true."
)

LABEL_PURCHASE: Final = "the purchase date"
LABEL_DEFECT: Final = "the date you first noticed the problem"
LABEL_REFUSAL: Final = "the date of the refusal"


class Inconsistency(NamedTuple):
    """One thing that does not fit: a stable code, what is wrong, and what to ask."""

    code: str
    detail: str
    question: str


class _Dated(NamedTuple):
    label: str
    value: date


def _dated(label: str, field: Tracked[date]) -> _Dated | None:
    """Return the labelled date only if the field is PROVIDED; otherwise None."""
    if field.status is FieldStatus.PROVIDED and field.value is not None:
        return _Dated(label, field.value)
    return None


def _fmt(value: date) -> str:
    return f"{value:%d %B %Y}"


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _complaint_labels(index: int, total: int) -> tuple[str, str]:
    """Labels for an earlier complaint's date and the date of the reply to it."""
    if total == 1:
        return (
            "the date of your earlier complaint",
            "the date of the reply to your earlier complaint",
        )
    return (
        f"the date of earlier complaint {index}",
        f"the date of the reply to earlier complaint {index}",
    )


def _must_follow(later: _Dated | None, earlier: _Dated | None, code: str) -> Inconsistency | None:
    """Flag when ``later`` falls strictly before ``earlier`` (equal dates are fine)."""
    if later is None or earlier is None or later.value >= earlier.value:
        return None
    return Inconsistency(
        code,
        f"{_capital(later.label)} ({_fmt(later.value)}) is earlier than "
        f"{earlier.label} ({_fmt(earlier.value)})",
        f"Please confirm {earlier.label} and {later.label}.",
    )


def find_inconsistencies(case: Case) -> list[Inconsistency]:
    """Return everything in the case that does not fit together, in a fixed order."""
    reference = case.meta.reference_date
    purchase = _dated(LABEL_PURCHASE, case.purchase.date)
    defect = _dated(LABEL_DEFECT, case.defect_or_deficiency.first_noticed_date)
    refusal = _dated(LABEL_REFUSAL, case.refusal_or_inaction.date)

    total = len(case.prior_complaints)
    complaints: list[tuple[_Dated | None, _Dated | None]] = []
    for index, item in enumerate(case.prior_complaints, start=1):
        complaint_label, reply_label = _complaint_labels(index, total)
        complaints.append(
            (_dated(complaint_label, item.date), _dated(reply_label, item.response_date))
        )

    findings: list[Inconsistency | None] = []

    everything: list[_Dated | None] = [purchase, defect, refusal]
    for complaint, reply in complaints:
        everything.extend([complaint, reply])
    for dated in everything:
        if dated is not None and dated.value > reference:
            findings.append(
                Inconsistency(
                    FUTURE_DATE,
                    f"{_capital(dated.label)} ({_fmt(dated.value)}) is after the date of this "
                    f"report ({_fmt(reference)})",
                    f"Could you check {dated.label}? It is shown as {_fmt(dated.value)}, "
                    "which is in the future.",
                )
            )

    findings.append(_must_follow(defect, purchase, DEFECT_BEFORE_PURCHASE))
    findings.append(_must_follow(refusal, purchase, REFUSAL_BEFORE_PURCHASE))
    findings.append(_must_follow(refusal, defect, REFUSAL_BEFORE_DEFECT))
    for complaint, reply in complaints:
        findings.append(_must_follow(complaint, purchase, PRIOR_COMPLAINT_BEFORE_PURCHASE))
        findings.append(_must_follow(complaint, defect, PRIOR_COMPLAINT_BEFORE_DEFECT))
        findings.append(_must_follow(reply, complaint, RESPONSE_BEFORE_COMPLAINT))

    paid_field = case.purchase.consideration_paid
    paid = paid_field.value if paid_field.status is FieldStatus.PROVIDED else None
    if paid is not None:
        for relief in case.relief_sought:
            asked = relief.amount.value if relief.amount.status is FieldStatus.PROVIDED else None
            is_refund = relief.type.status is FieldStatus.PROVIDED and (
                relief.type.value is Relief.REFUND
            )
            if is_refund and asked is not None and asked > paid:
                findings.append(
                    Inconsistency(
                        REFUND_ABOVE_PAID,
                        f"You are asking for a refund of Rs {format_rupees(asked)}, but you "
                        f"said you paid Rs {format_rupees(paid)}",
                        f"Is the refund amount right? You said you paid Rs {format_rupees(paid)}.",
                    )
                )

    return [finding for finding in findings if finding is not None]


def check_consistency(case: Case) -> RuleResult:
    """Check that the dates and amounts in the case fit together.

    Args:
        case: The structured case; uses the purchase, defect, refusal, prior
            complaint and relief details, and ``case.meta.reference_date``.

    Returns:
        ``FLAGGED`` / ``INCONSISTENCIES_FOUND`` with the findings in the flat
        evidence (``finding_count``, ``finding_1``, ``finding_1_detail``,
        ``finding_1_question``, ...) and the first finding's question in
        ``evidence["follow_up_question"]``, or ``OK`` / ``CONSISTENT``.
        ``next_actions`` is left empty for the engine to fill from actions.yaml.
    """
    findings = find_inconsistencies(case)
    evidence: dict[str, EvidenceValue] = {
        "finding_count": len(findings),
        "reference_date": case.meta.reference_date,
    }

    if not findings:
        return RuleResult(
            rule=RULE_NAME,
            status=Status.OK,
            reason_code=CONSISTENT,
            message=(
                "The dates and amounts you gave fit together. This only checks that they are "
                "consistent with each other, not that they are true."
            ),
            evidence=evidence,
            legal_basis=(LEGAL_BASIS_NOTE,),
        )

    for number, finding in enumerate(findings, start=1):
        evidence[f"finding_{number}"] = finding.code
        evidence[f"finding_{number}_detail"] = finding.detail
        evidence[f"finding_{number}_question"] = finding.question
    evidence[FOLLOW_UP_QUESTION_KEY] = findings[0].question

    if len(findings) == 1:
        body = findings[0].detail
    else:
        body = "; ".join(f"({number}) {item.detail}" for number, item in enumerate(findings, 1))
    return RuleResult(
        rule=RULE_NAME,
        status=Status.FLAGGED,
        reason_code=INCONSISTENCIES_FOUND,
        message=(
            f"Some of the details you gave do not seem to fit together: {body}. "
            "Please check them. If they are correct as stated, tell a professional about "
            "them, because the notice repeats what you have told us."
        ),
        evidence=evidence,
        legal_basis=(LEGAL_BASIS_NOTE,),
    )