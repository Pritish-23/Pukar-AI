"""Three-valued limitation check (build plan, section 3).

Legal basis: Section 69, Consumer Protection Act, 2019. The period (years) and
the legal-basis text come from ``config/legal/limitation.yaml``. The statute
says the period runs from "the date on which the cause of action has arisen"
without saying which date that is, so the rule computes two deadlines:

* earliest plausible start (purchase or first noticed defect) + period
* latest plausible start (latest purchase/defect/refusal/complaint/response) + period

and compares both with the injected ``case.meta.reference_date``.

Conventions:
* A deadline equal to the reference date still counts as within time.
* Deadlines use ``relativedelta(years=N)``. For a 29 February start, the
  deadline falls on 28 February N years later when that year is not a leap year
  (29 Feb 2024 + 2 years = 28 Feb 2026).
* Only PROVIDED dates are used. MISSING or UNCERTAIN dates never feed a verdict.

This module reads no files, never reads the clock and prints nothing.
"""

from datetime import date
from typing import Final

from dateutil.relativedelta import relativedelta

from pukar.config_loader import LimitationConfig
from pukar.rules.types import EvidenceValue, RuleResult
from pukar.schema.case import Case, Tracked
from pukar.schema.common import FieldStatus, Status

RULE_NAME: Final = "limitation"

WITHIN_PERIOD: Final = "WITHIN_PERIOD"
PERIOD_EXPIRED: Final = "PERIOD_EXPIRED"
AMBIGUOUS_START_DATE: Final = "AMBIGUOUS_START_DATE"
MISSING_PURCHASE_DATE: Final = "MISSING_PURCHASE_DATE"
MISSING_LATER_EVENT: Final = "MISSING_LATER_EVENT"
CONTINUING_DEFECT: Final = "CONTINUING_DEFECT"

# Every STATUS/REASON_CODE this rule can return. The actions.yaml coverage test
# (Step 1.14) uses this so no result is left without an action plan.
LIMITATION_RESULT_KEYS: Final[tuple[str, ...]] = (
    f"{Status.WITHIN.value}/{WITHIN_PERIOD}",
    f"{Status.LIKELY_BARRED.value}/{PERIOD_EXPIRED}",
    f"{Status.NEEDS_REVIEW.value}/{AMBIGUOUS_START_DATE}",
    f"{Status.NEEDS_REVIEW.value}/{MISSING_PURCHASE_DATE}",
    f"{Status.NEEDS_REVIEW.value}/{MISSING_LATER_EVENT}",
    f"{Status.NEEDS_REVIEW.value}/{CONTINUING_DEFECT}",
)

DatedEvent = tuple[date, str]


def add_years(start: date, years: int) -> date:
    """Return ``start`` plus ``years`` (29 Feb rolls back to 28 Feb in non-leap years)."""
    return start + relativedelta(years=years)


def _provided_date(field: Tracked[date]) -> date | None:
    """Return the date only if the field is PROVIDED; otherwise None."""
    if field.status is FieldStatus.PROVIDED:
        return field.value
    return None


def _start_events(case: Case) -> list[DatedEvent]:
    """Provided purchase and first-noticed-defect dates."""
    events: list[DatedEvent] = []
    purchase = _provided_date(case.purchase.date)
    if purchase is not None:
        events.append((purchase, "purchase date"))
    noticed = _provided_date(case.defect_or_deficiency.first_noticed_date)
    if noticed is not None:
        events.append((noticed, "first noticed defect"))
    return events


def _later_events(case: Case) -> tuple[list[DatedEvent], bool]:
    """Provided refusal / prior-complaint dates, and whether any such date is UNCERTAIN."""
    candidates: list[tuple[str, Tracked[date]]] = [("refusal", case.refusal_or_inaction.date)]
    for index, complaint in enumerate(case.prior_complaints, start=1):
        candidates.append((f"prior complaint {index}", complaint.date))
        candidates.append((f"response to prior complaint {index}", complaint.response_date))

    events: list[DatedEvent] = []
    any_uncertain = False
    for label, field in candidates:
        value = _provided_date(field)
        if value is not None:
            events.append((value, label))
        elif field.status is FieldStatus.UNCERTAIN:
            any_uncertain = True
    return events, any_uncertain


def _fmt(value: date) -> str:
    return f"{value:%d %B %Y}"


def _result(
    config: LimitationConfig,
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
        legal_basis=config.legal_basis,
    )


def check_limitation(case: Case, config: LimitationConfig) -> RuleResult:
    """Decide whether the complaint is within the limitation period.

    Args:
        case: The structured case. ``case.meta.reference_date`` is the date the
            check is made against.
        config: Limitation period and legal basis from ``limitation.yaml``.

    Returns:
        A ``RuleResult`` with status WITHIN, LIKELY_BARRED or NEEDS_REVIEW.
        ``next_actions`` is left empty for the engine to fill from actions.yaml.
    """
    reference = case.meta.reference_date
    years = config.period_years
    base_evidence: dict[str, EvidenceValue] = {
        "reference_date": reference,
        "period_years": years,
    }

    purchase_date = _provided_date(case.purchase.date)
    if purchase_date is None:
        evidence = dict(base_evidence)
        evidence["purchase_date_status"] = case.purchase.date.status.value
        return _result(
            config,
            Status.NEEDS_REVIEW,
            MISSING_PURCHASE_DATE,
            "The purchase date is missing or unclear, so the filing period cannot be "
            "worked out yet. Please provide the date you bought the product or service.",
            evidence,
        )

    starts = _start_events(case)
    later, later_uncertain = _later_events(case)
    earliest_start, earliest_source = min(starts, key=lambda event: event[0])
    latest_start, latest_source = max(starts + later, key=lambda event: event[0])
    earliest_deadline = add_years(earliest_start, years)
    latest_deadline = add_years(latest_start, years)

    evidence = dict(base_evidence)
    evidence.update(
        {
            "earliest_start": earliest_start,
            "earliest_start_source": earliest_source,
            "earliest_deadline": earliest_deadline,
            "latest_start": latest_start,
            "latest_start_source": latest_source,
            "latest_deadline": latest_deadline,
        }
    )

    earliest_in_time = earliest_deadline >= reference
    latest_in_time = latest_deadline >= reference

    if earliest_in_time and latest_in_time:
        return _result(
            config,
            Status.WITHIN,
            WITHIN_PERIOD,
            f"On the dates given, the complaint is within the {years}-year period. Even "
            f"counting from the earliest date ({_fmt(earliest_start)}), the last day to file "
            f"is {_fmt(earliest_deadline)}.",
            evidence,
        )

    if not earliest_in_time and latest_in_time:
        return _result(
            config,
            Status.NEEDS_REVIEW,
            AMBIGUOUS_START_DATE,
            f"The result depends on which date the {years}-year period starts from. Counting "
            f"from the earliest date ({_fmt(earliest_start)}) it ended on "
            f"{_fmt(earliest_deadline)}, before {_fmt(reference)}. Counting from the latest "
            f"date ({_fmt(latest_start)}) it runs until {_fmt(latest_deadline)}. A professional "
            "should say which date applies to your situation.",
            evidence,
        )

    # Both deadlines have passed. Do not call it barred before later events are asked.
    if later_uncertain or (not later and not case.defect_or_deficiency.ongoing.value):
        evidence["later_events_recorded"] = len(later)
        return _result(
            config,
            Status.NEEDS_REVIEW,
            MISSING_LATER_EVENT,
            f"Counting from {_fmt(earliest_start)}, the {years}-year period ended on "
            f"{_fmt(earliest_deadline)}, before {_fmt(reference)}. Before reaching any "
            "conclusion we need to ask whether anything happened later, such as a refusal or "
            "rejection, a fresh complaint or a reply from the company, because that can "
            "change the date the period starts from.",
            evidence,
        )

    if case.defect_or_deficiency.ongoing.value is True:
        return _result(
            config,
            Status.NEEDS_REVIEW,
            CONTINUING_DEFECT,
            f"Counted from the dates given, the {years}-year period ended on "
            f"{_fmt(latest_deadline)}, before {_fmt(reference)}. But you said the problem is "
            "continuing. Whether a continuing problem changes the date the period starts "
            "from is a legal question for a professional.",
            evidence,
        )

    return _result(
        config,
        Status.LIKELY_BARRED,
        PERIOD_EXPIRED,
        f"Counting {years} years from every date we have, including the latest "
        f"({_fmt(latest_start)}, {latest_source}), the period ended on {_fmt(latest_deadline)}, "
        f"before {_fmt(reference)}. A Commission may still admit a late complaint if "
        "sufficient cause for the delay is shown; that is for the Commission to decide.",
        evidence,
    )
