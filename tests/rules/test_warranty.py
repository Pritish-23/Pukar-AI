"""Tests for the warranty-window rule (build plan, section 3.3).

Unit tests use in-memory cases only; the rule needs no config and the tests never
touch the network or a model. The expected results are typed into this file on
purpose, as an independent check on the rule. Property tests use Hypothesis.
"""

import calendar
from datetime import date, datetime
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from pukar.rules.consumer_status import FOLLOW_UP_QUESTION_KEY
from pukar.rules.warranty import (
    LEGAL_BASIS_NOTE,
    TERMS_UNAVAILABLE_NOTE,
    WARRANTY_RESULT_KEYS,
    check_warranty,
)
from pukar.schema.case import Case, Tracked
from pukar.schema.common import Status


def make_case(
    *,
    purchase: Any = None,
    months: Any = None,
    defect: Any = None,
    start: Any = None,
    terms: Any = None,
) -> Case:
    """Build a minimal Case. ``None`` means the field is MISSING."""
    return Case.model_validate(
        {
            "meta": {
                "case_id": "test-case",
                "language": "hinglish",
                "reference_date": "2026-11-21",
                "created_at": datetime(2026, 11, 21, 10, 0),
            },
            "purchase": {"date": purchase},
            "warranty": {"months": months, "start_date": start, "terms_available": terms},
            "defect_or_deficiency": {"first_noticed_date": defect},
        }
    )


# (kwargs, status, reason, warranty_end, days_left, days_after)
CASES = [
    pytest.param(
        {"purchase": date(2025, 3, 15), "months": 12, "defect": date(2025, 12, 1)},
        Status.OK,
        "DEFECT_WITHIN_WARRANTY",
        date(2026, 3, 15),
        104,
        None,
        id="inside-warranty",
    ),
    pytest.param(
        {"purchase": date(2025, 3, 15), "months": 12, "defect": date(2026, 3, 15)},
        Status.OK,
        "DEFECT_WITHIN_WARRANTY",
        date(2026, 3, 15),
        0,
        None,
        id="last-day-counts-as-inside",
    ),
    pytest.param(
        {"purchase": date(2025, 3, 15), "months": 12, "defect": date(2026, 3, 16)},
        Status.FLAGGED,
        "DEFECT_OUTSIDE_WARRANTY",
        date(2026, 3, 15),
        None,
        1,
        id="one-day-after-the-end",
    ),
    pytest.param(
        {"purchase": date(2025, 3, 15), "months": 12, "defect": date(2025, 3, 15)},
        Status.OK,
        "DEFECT_WITHIN_WARRANTY",
        date(2026, 3, 15),
        365,
        None,
        id="problem-on-the-start-day",
    ),
    pytest.param(
        {
            "purchase": date(2025, 3, 15),
            "months": 12,
            "start": date(2025, 4, 1),
            "defect": date(2026, 3, 20),
        },
        Status.OK,
        "DEFECT_WITHIN_WARRANTY",
        date(2026, 4, 1),
        12,
        None,
        id="explicit-start-beats-purchase-date",
    ),
    pytest.param(
        {"purchase": date(2025, 1, 31), "months": 1, "defect": date(2025, 2, 28)},
        Status.OK,
        "DEFECT_WITHIN_WARRANTY",
        date(2025, 2, 28),
        0,
        None,
        id="month-end-clamps-to-28-feb",
    ),
    pytest.param(
        {"purchase": date(2024, 1, 31), "months": 1, "defect": date(2024, 2, 29)},
        Status.OK,
        "DEFECT_WITHIN_WARRANTY",
        date(2024, 2, 29),
        0,
        None,
        id="month-end-clamps-to-29-feb-in-leap-year",
    ),
    pytest.param(
        {"purchase": date(2024, 2, 29), "months": 12, "defect": date(2025, 2, 28)},
        Status.OK,
        "DEFECT_WITHIN_WARRANTY",
        date(2025, 2, 28),
        0,
        None,
        id="leap-day-start-last-day",
    ),
    pytest.param(
        {"purchase": date(2024, 2, 29), "months": 12, "defect": date(2025, 3, 1)},
        Status.FLAGGED,
        "DEFECT_OUTSIDE_WARRANTY",
        date(2025, 2, 28),
        None,
        1,
        id="leap-day-start-one-day-late",
    ),
    pytest.param(
        {"purchase": date(2020, 1, 1), "months": 60, "defect": date(2024, 12, 31)},
        Status.OK,
        "DEFECT_WITHIN_WARRANTY",
        date(2025, 1, 1),
        1,
        None,
        id="long-warranty-one-day-left",
    ),
    pytest.param(
        {"purchase": date(2025, 3, 15), "defect": date(2025, 12, 1)},
        Status.NEEDS_REVIEW,
        "MISSING_WARRANTY_MONTHS",
        None,
        None,
        None,
        id="months-missing",
    ),
    pytest.param(
        {"purchase": date(2025, 3, 15), "months": -1, "defect": date(2025, 12, 1)},
        Status.NEEDS_REVIEW,
        "MISSING_WARRANTY_MONTHS",
        None,
        None,
        None,
        id="months-negative",
    ),
    pytest.param(
        {"months": 12, "defect": date(2025, 12, 1)},
        Status.NEEDS_REVIEW,
        "MISSING_WARRANTY_START",
        None,
        None,
        None,
        id="no-start-and-no-purchase-date",
    ),
    pytest.param(
        {"purchase": date(2025, 3, 15), "months": 12},
        Status.NEEDS_REVIEW,
        "MISSING_DEFECT_DATE",
        None,
        None,
        None,
        id="no-defect-date",
    ),
    pytest.param(
        {"purchase": date(2025, 3, 15), "months": 12, "defect": date(2025, 3, 1)},
        Status.NEEDS_REVIEW,
        "DEFECT_BEFORE_WARRANTY_START",
        None,
        None,
        None,
        id="problem-before-purchase",
    ),
    pytest.param(
        {
            "purchase": date(2025, 3, 15),
            "months": 12,
            "start": date(2025, 4, 1),
            "defect": date(2025, 3, 20),
        },
        Status.NEEDS_REVIEW,
        "DEFECT_BEFORE_WARRANTY_START",
        None,
        None,
        None,
        id="problem-before-explicit-start",
    ),
    pytest.param(
        {"purchase": date(2025, 3, 15), "months": 0, "defect": date(2025, 12, 1)},
        Status.OK,
        "NO_WARRANTY",
        None,
        None,
        None,
        id="zero-months-means-no-warranty",
    ),
    pytest.param(
        {"months": 0},
        Status.OK,
        "NO_WARRANTY",
        None,
        None,
        None,
        id="no-warranty-needs-no-other-dates",
    ),
]


@pytest.mark.parametrize(("kwargs", "status", "reason", "end", "left", "after"), CASES)
def test_expected_results(
    kwargs: dict[str, Any],
    status: Status,
    reason: str,
    end: date | None,
    left: int | None,
    after: int | None,
) -> None:
    result = check_warranty(make_case(**kwargs))
    assert result.status is status
    assert result.reason_code == reason
    assert result.evidence.get("warranty_end") == end
    assert result.evidence.get("days_left_in_warranty") == left
    assert result.evidence.get("days_after_warranty_end") == after


@pytest.mark.parametrize(("kwargs", "status", "reason", "end", "left", "after"), CASES)
def test_every_result_has_required_parts(
    kwargs: dict[str, Any],
    status: Status,
    reason: str,
    end: date | None,
    left: int | None,
    after: int | None,
) -> None:
    result = check_warranty(make_case(**kwargs))
    assert result.rule == "warranty"
    assert result.key in WARRANTY_RESULT_KEYS
    assert result.message
    assert result.legal_basis == (LEGAL_BASIS_NOTE,)
    assert result.next_actions == ()


@pytest.mark.parametrize(("kwargs", "status", "reason", "end", "left", "after"), CASES)
def test_follow_up_question_only_when_review_is_needed(
    kwargs: dict[str, Any],
    status: Status,
    reason: str,
    end: date | None,
    left: int | None,
    after: int | None,
) -> None:
    result = check_warranty(make_case(**kwargs))
    if status is Status.NEEDS_REVIEW:
        question = result.evidence[FOLLOW_UP_QUESTION_KEY]
        assert isinstance(question, str)
        assert question.strip()
    else:
        assert FOLLOW_UP_QUESTION_KEY not in result.evidence


def test_result_keys_are_seven_distinct_outcomes() -> None:
    assert len(WARRANTY_RESULT_KEYS) == 7
    assert len(set(WARRANTY_RESULT_KEYS)) == 7
    assert {key.split("/")[1] for key in WARRANTY_RESULT_KEYS} == {
        param.values[2] for param in CASES
    }


def test_evidence_records_the_dates_used() -> None:
    result = check_warranty(
        make_case(purchase=date(2025, 3, 15), months=12, defect=date(2025, 12, 1), terms=True)
    )
    assert result.evidence["warranty_months"] == 12
    assert result.evidence["warranty_terms_available"] is True
    assert result.evidence["warranty_start"] == date(2025, 3, 15)
    assert result.evidence["warranty_start_source"] == "purchase date"
    assert result.evidence["defect_date"] == date(2025, 12, 1)


def test_evidence_names_the_explicit_start_as_source() -> None:
    result = check_warranty(
        make_case(
            purchase=date(2025, 3, 15),
            months=12,
            start=date(2025, 4, 1),
            defect=date(2025, 12, 1),
        )
    )
    assert result.evidence["warranty_start"] == date(2025, 4, 1)
    assert result.evidence["warranty_start_source"] == "warranty start date"


def test_evidence_omits_answers_that_were_never_given() -> None:
    result = check_warranty(make_case(purchase=date(2025, 3, 15)))
    assert "warranty_months" not in result.evidence
    assert "warranty_terms_available" not in result.evidence
    assert "warranty_start" not in result.evidence
    assert "defect_date" not in result.evidence


def test_uncertain_months_are_not_used() -> None:
    case = make_case(purchase=date(2025, 3, 15), defect=date(2025, 12, 1))
    case.warranty.months = Tracked.uncertain(12)
    result = check_warranty(case)
    assert result.reason_code == "MISSING_WARRANTY_MONTHS"
    assert "warranty_months" not in result.evidence


def test_uncertain_start_date_falls_back_to_purchase_date() -> None:
    case = make_case(purchase=date(2025, 3, 15), months=12, defect=date(2025, 12, 1))
    case.warranty.start_date = Tracked.uncertain(date(2025, 4, 1))
    result = check_warranty(case)
    assert result.evidence["warranty_start"] == date(2025, 3, 15)
    assert result.evidence["warranty_start_source"] == "purchase date"


def test_uncertain_purchase_date_is_not_used() -> None:
    case = make_case(months=12, defect=date(2025, 12, 1))
    case.purchase.date = Tracked.uncertain(date(2025, 3, 15))
    result = check_warranty(case)
    assert result.reason_code == "MISSING_WARRANTY_START"


def test_uncertain_defect_date_is_not_used() -> None:
    case = make_case(purchase=date(2025, 3, 15), months=12)
    case.defect_or_deficiency.first_noticed_date = Tracked.uncertain(date(2025, 12, 1))
    result = check_warranty(case)
    assert result.reason_code == "MISSING_DEFECT_DATE"


def test_uncertain_terms_available_is_not_used() -> None:
    case = make_case(purchase=date(2025, 3, 15), months=12, defect=date(2025, 12, 1))
    case.warranty.terms_available = Tracked.uncertain(False)
    result = check_warranty(case)
    assert "warranty_terms_available" not in result.evidence
    assert TERMS_UNAVAILABLE_NOTE not in result.message


def test_message_for_a_problem_inside_the_warranty() -> None:
    result = check_warranty(
        make_case(purchase=date(2025, 3, 15), months=12, defect=date(2025, 12, 1))
    )
    assert "first noticed on 01 December 2025, inside the warranty period" in result.message
    assert "Counting 12 months from 15 March 2025 (the purchase date)" in result.message
    assert "the warranty ran until 15 March 2026" in result.message
    assert "104 days before it ended" in result.message


def test_message_for_the_last_day() -> None:
    result = check_warranty(
        make_case(purchase=date(2025, 3, 15), months=12, defect=date(2026, 3, 15))
    )
    assert "on its last day" in result.message


def test_message_uses_singular_day_and_month() -> None:
    inside = check_warranty(
        make_case(purchase=date(2025, 1, 31), months=1, defect=date(2025, 2, 27))
    )
    assert "Counting 1 month from 31 January 2025" in inside.message
    assert "1 day before it ended" in inside.message
    outside = check_warranty(
        make_case(purchase=date(2025, 3, 15), months=12, defect=date(2026, 3, 16))
    )
    assert "1 day before the problem was noticed" in outside.message


def test_message_for_a_problem_outside_the_warranty() -> None:
    result = check_warranty(
        make_case(purchase=date(2025, 3, 15), months=12, defect=date(2026, 3, 20))
    )
    assert "outside the warranty period" in result.message
    assert "the warranty ended on 15 March 2026, 5 days before the problem" in result.message
    assert "question for a professional" in result.message


def test_message_names_the_explicit_start_date_source() -> None:
    result = check_warranty(
        make_case(
            purchase=date(2025, 3, 15),
            months=12,
            start=date(2025, 4, 1),
            defect=date(2025, 12, 1),
        )
    )
    assert "from 01 April 2025 (the warranty start date)" in result.message


def test_message_for_a_problem_before_the_start() -> None:
    result = check_warranty(
        make_case(purchase=date(2025, 3, 15), months=12, defect=date(2025, 3, 1))
    )
    assert "does not look right" in result.message
    assert "01 March 2025" in result.message
    assert "15 March 2025" in result.message


@pytest.mark.parametrize(
    ("terms", "note_expected"),
    [(False, True), (True, False), (None, False)],
)
def test_terms_unavailable_note_only_when_terms_are_unavailable(
    terms: bool | None, note_expected: bool
) -> None:
    for defect in (date(2025, 12, 1), date(2026, 3, 20)):
        result = check_warranty(
            make_case(purchase=date(2025, 3, 15), months=12, defect=defect, terms=terms)
        )
        assert (TERMS_UNAVAILABLE_NOTE in result.message) is note_expected


def test_terms_note_is_not_added_when_the_check_stops_early() -> None:
    result = check_warranty(make_case(purchase=date(2025, 3, 15), terms=False))
    assert TERMS_UNAVAILABLE_NOTE not in result.message


def test_messages_make_no_verdict_or_prediction() -> None:
    forbidden = (
        "you are entitled",
        "you are not entitled",
        "will win",
        "will succeed",
        "your complaint will",
        "your claim will",
        "warranty claim is valid",
        "warranty claim is invalid",
    )
    for param in CASES:
        text = check_warranty(make_case(**param.values[0])).message.lower()
        for phrase in forbidden:
            assert phrase not in text


# ---------------------------------------------------------------------------
# Property tests (Hypothesis)
# ---------------------------------------------------------------------------


def add_months(start: date, count: int) -> date:
    """Independent month arithmetic: clamp to the last day of the target month."""
    total = start.year * 12 + (start.month - 1) + count
    year, month_index = divmod(total, 12)
    month = month_index + 1
    return date(year, month, min(start.day, calendar.monthrange(year, month)[1]))


def oracle(
    purchase: date | None, months: int | None, defect: date | None, start: date | None
) -> tuple[str, date | None]:
    """Independent decision function: (STATUS/REASON key, warranty end)."""
    if months is None or months < 0:
        return "NEEDS_REVIEW/MISSING_WARRANTY_MONTHS", None
    if months == 0:
        return "OK/NO_WARRANTY", None
    begin = start if start is not None else purchase
    if begin is None:
        return "NEEDS_REVIEW/MISSING_WARRANTY_START", None
    if defect is None:
        return "NEEDS_REVIEW/MISSING_DEFECT_DATE", None
    if defect < begin:
        return "NEEDS_REVIEW/DEFECT_BEFORE_WARRANTY_START", None
    end = add_months(begin, months)
    if defect <= end:
        return "OK/DEFECT_WITHIN_WARRANTY", end
    return "FLAGGED/DEFECT_OUTSIDE_WARRANTY", end


any_date = st.dates(min_value=date(2000, 1, 1), max_value=date(2040, 12, 31))
optional_date = st.none() | any_date
optional_months = st.none() | st.integers(min_value=-3, max_value=120)
optional_bool = st.none() | st.booleans()


@settings(max_examples=200, deadline=None)
@given(
    purchase=optional_date,
    months=optional_months,
    defect=optional_date,
    start=optional_date,
    terms=optional_bool,
)
def test_property_never_crashes_and_is_well_formed(
    purchase: date | None,
    months: int | None,
    defect: date | None,
    start: date | None,
    terms: bool | None,
) -> None:
    result = check_warranty(
        make_case(purchase=purchase, months=months, defect=defect, start=start, terms=terms)
    )
    assert result.key in WARRANTY_RESULT_KEYS
    assert result.next_actions == ()
    for value in result.evidence.values():
        assert not isinstance(value, float)
    assert (FOLLOW_UP_QUESTION_KEY in result.evidence) == (result.status is Status.NEEDS_REVIEW)


@settings(max_examples=200, deadline=None)
@given(purchase=optional_date, months=optional_months, defect=optional_date, start=optional_date)
def test_property_matches_independent_oracle(
    purchase: date | None, months: int | None, defect: date | None, start: date | None
) -> None:
    result = check_warranty(make_case(purchase=purchase, months=months, defect=defect, start=start))
    expected_key, expected_end = oracle(purchase, months, defect, start)
    assert result.key == expected_key
    assert result.evidence.get("warranty_end") == expected_end


@settings(max_examples=200, deadline=None)
@given(
    start=any_date,
    months=st.integers(min_value=1, max_value=120),
    first=any_date,
    second=any_date,
)
def test_property_earlier_problem_dates_stay_inside(
    start: date, months: int, first: date, second: date
) -> None:
    """If a later problem date is inside the warranty, every earlier one (from the start) is too."""
    earlier, later = sorted((first, second))
    if earlier < start:
        return
    at_later = check_warranty(make_case(purchase=start, months=months, defect=later))
    at_earlier = check_warranty(make_case(purchase=start, months=months, defect=earlier))
    if at_later.reason_code == "DEFECT_WITHIN_WARRANTY":
        assert at_earlier.reason_code == "DEFECT_WITHIN_WARRANTY"


@settings(max_examples=200, deadline=None)
@given(
    start=any_date,
    defect=any_date,
    short=st.integers(min_value=1, max_value=120),
    extra=st.integers(min_value=0, max_value=60),
)
def test_property_longer_warranty_never_turns_inside_into_outside(
    start: date, defect: date, short: int, extra: int
) -> None:
    if defect < start:
        return
    shorter = check_warranty(make_case(purchase=start, months=short, defect=defect))
    longer = check_warranty(make_case(purchase=start, months=short + extra, defect=defect))
    if shorter.reason_code == "DEFECT_WITHIN_WARRANTY":
        assert longer.reason_code == "DEFECT_WITHIN_WARRANTY"
