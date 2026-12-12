"""Tests for the consistency rule (build plan, section 3.3).

Cases are built in memory; the rule needs no config. Expected results are typed
here by hand, and the property test uses a separately written oracle.
"""

import copy
from datetime import date, datetime, timedelta
from typing import Any, cast

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from pukar.rules.consistency import (
    CONSISTENCY_FINDING_CODES,
    CONSISTENCY_RESULT_KEYS,
    LEGAL_BASIS_NOTE,
    check_consistency,
    find_inconsistencies,
)
from pukar.rules.consumer_status import FOLLOW_UP_QUESTION_KEY
from pukar.schema.case import Case
from pukar.schema.common import Status

REFERENCE = date(2026, 11, 21)

META: dict[str, Any] = {
    "case_id": "test-case",
    "language": "hinglish",
    "reference_date": REFERENCE,
    "created_at": datetime(2026, 11, 21, 10, 0),
}

# A consistent case: purchase, then defect, complaint, reply and refusal.
BASE: dict[str, Any] = {
    "purchase": {"date": "2025-03-15", "consideration_paid": "42000"},
    "defect_or_deficiency": {"first_noticed_date": "2025-04-01"},
    "prior_complaints": [{"date": "2025-04-05", "response_date": "2025-04-10"}],
    "refusal_or_inaction": {"date": "2025-05-01"},
    "relief_sought": [{"type": "REFUND", "amount": "42000"}],
}


def make_case(**changes: Any) -> Case:
    """Build a Case from BASE with whole sections overridden."""
    data = copy.deepcopy(BASE)
    data.update(changes)
    return Case.model_validate({"meta": META, **data})


def codes(case: Case) -> list[str]:
    return [finding.code for finding in find_inconsistencies(case)]


def uncertain(value: Any) -> dict[str, Any]:
    return {"value": value, "status": "UNCERTAIN"}


def purchase(when: Any = "2025-03-15", paid: Any = "42000") -> dict[str, Any]:
    return {"date": when, "consideration_paid": paid}


FLAGGED_CASES = [
    pytest.param(
        {"defect_or_deficiency": {"first_noticed_date": "2025-03-14"}},
        ["DEFECT_BEFORE_PURCHASE"],
        id="defect-one-day-before-purchase",
    ),
    pytest.param(
        {
            "defect_or_deficiency": {},
            "prior_complaints": [],
            "refusal_or_inaction": {"date": "2025-03-01"},
        },
        ["REFUSAL_BEFORE_PURCHASE"],
        id="refusal-before-purchase",
    ),
    pytest.param(
        {"refusal_or_inaction": {"date": "2025-03-20"}},
        ["REFUSAL_BEFORE_DEFECT"],
        id="refusal-before-defect",
    ),
    pytest.param(
        {"defect_or_deficiency": {}, "prior_complaints": [{"date": "2025-03-01"}]},
        ["PRIOR_COMPLAINT_BEFORE_PURCHASE"],
        id="complaint-before-purchase",
    ),
    pytest.param(
        {"prior_complaints": [{"date": "2025-03-20"}]},
        ["PRIOR_COMPLAINT_BEFORE_DEFECT"],
        id="complaint-before-defect",
    ),
    pytest.param(
        {"prior_complaints": [{"date": "2025-04-05", "response_date": "2025-04-04"}]},
        ["RESPONSE_BEFORE_COMPLAINT"],
        id="reply-before-complaint",
    ),
    pytest.param(
        {"refusal_or_inaction": {"date": "2026-11-22"}},
        ["FUTURE_DATE"],
        id="one-day-in-the-future",
    ),
    pytest.param(
        {"relief_sought": [{"type": "REFUND", "amount": "42000.01"}]},
        ["REFUND_ABOVE_PAID"],
        id="refund-one-paisa-above-paid",
    ),
]


@pytest.mark.parametrize(("changes", "expected"), FLAGGED_CASES)
def test_each_problem_is_flagged(changes: dict[str, Any], expected: list[str]) -> None:
    result = check_consistency(make_case(**changes))
    assert result.status is Status.FLAGGED
    assert result.reason_code == "INCONSISTENCIES_FOUND"
    assert result.key in CONSISTENCY_RESULT_KEYS
    assert result.evidence["finding_count"] == len(expected)
    assert [result.evidence[f"finding_{n}"] for n in range(1, len(expected) + 1)] == expected
    assert result.evidence[FOLLOW_UP_QUESTION_KEY] == result.evidence["finding_1_question"]
    assert result.legal_basis == (LEGAL_BASIS_NOTE,)
    assert result.next_actions == ()


def test_the_cases_above_cover_every_finding_code() -> None:
    covered = {code for param in FLAGGED_CASES for code in cast(list[str], param.values[1])}
    assert covered == set(CONSISTENCY_FINDING_CODES)


def test_consistent_case_is_ok() -> None:
    result = check_consistency(make_case())
    assert result.key == "OK/CONSISTENT"
    assert result.evidence == {"finding_count": 0, "reference_date": REFERENCE}
    assert "not that they are true" in result.message


def test_empty_case_is_ok() -> None:
    assert check_consistency(Case.model_validate({"meta": META})).status is Status.OK


def test_same_day_dates_are_fine_including_the_reference_date() -> None:
    today = REFERENCE.isoformat()
    case = make_case(
        purchase=purchase(today),
        defect_or_deficiency={"first_noticed_date": today},
        prior_complaints=[{"date": today, "response_date": today}],
        refusal_or_inaction={"date": today},
    )
    assert codes(case) == []


@pytest.mark.parametrize(
    "changes",
    [
        {"purchase": purchase(uncertain("2025-06-01"))},
        {"defect_or_deficiency": {"first_noticed_date": uncertain("2025-01-01")}},
        {"refusal_or_inaction": {"date": uncertain("2027-01-01")}},
        {
            "purchase": purchase(paid=uncertain("100")),
            "relief_sought": [{"type": "REFUND", "amount": "500"}],
        },
        {"relief_sought": [{"type": "REFUND", "amount": uncertain("99999")}]},
        {"relief_sought": [{"type": uncertain("REFUND"), "amount": "99999"}]},
    ],
)
def test_uncertain_values_are_not_compared(changes: dict[str, Any]) -> None:
    assert codes(make_case(**changes)) == []


@pytest.mark.parametrize("relief", ["COMPENSATION", "REPLACEMENT", "REPAIR", "OTHER"])
def test_only_refunds_are_compared_with_the_amount_paid(relief: str) -> None:
    case = make_case(relief_sought=[{"type": relief, "amount": "99999"}])
    assert codes(case) == []


def test_refund_message_uses_indian_digit_grouping() -> None:
    case = make_case(
        purchase=purchase(paid="4200000"),
        relief_sought=[{"type": "REFUND", "amount": "5000000.50"}],
    )
    detail = find_inconsistencies(case)[0].detail
    assert detail == (
        "You are asking for a refund of Rs 50,00,000.50, but you said you paid Rs 42,00,000"
    )


def test_single_finding_message() -> None:
    case = make_case(refusal_or_inaction={"date": "2025-03-20"})
    result = check_consistency(case)
    assert result.message.startswith(
        "Some of the details you gave do not seem to fit together: The date of the refusal "
        "(20 March 2025) is earlier than the date you first noticed the problem "
        "(01 April 2025). Please check them."
    )


def test_several_findings_are_numbered_in_a_fixed_order() -> None:
    case = make_case(
        prior_complaints=[
            {"date": "2025-04-05"},
            {"date": "2025-04-20", "response_date": "2025-04-19"},
        ],
        refusal_or_inaction={"date": "2027-01-01"},
        relief_sought=[{"type": "REFUND", "amount": "50000"}],
    )
    assert codes(case) == ["FUTURE_DATE", "RESPONSE_BEFORE_COMPLAINT", "REFUND_ABOVE_PAID"]
    message = check_consistency(case).message
    assert "(1) " in message
    assert "(3) " in message
    assert "reply to earlier complaint 2" in message


DAYS = st.none() | st.integers(min_value=-5, max_value=5)


def day(offset: int | None) -> date | None:
    return None if offset is None else REFERENCE + timedelta(days=offset)


@settings(max_examples=300, deadline=None)
@given(bought=DAYS, noticed=DAYS, complained=DAYS, replied=DAYS, refused=DAYS)
def test_property_matches_independent_oracle(
    bought: int | None,
    noticed: int | None,
    complained: int | None,
    replied: int | None,
    refused: int | None,
) -> None:
    case = make_case(
        purchase=purchase(day(bought)),
        defect_or_deficiency={"first_noticed_date": day(noticed)},
        prior_complaints=[{"date": day(complained), "response_date": day(replied)}],
        refusal_or_inaction={"date": day(refused)},
    )
    future = [v for v in (bought, noticed, refused, complained, replied) if v is not None and v > 0]
    expected = ["FUTURE_DATE"] * len(future)
    pairs = [
        (noticed, bought, "DEFECT_BEFORE_PURCHASE"),
        (refused, bought, "REFUSAL_BEFORE_PURCHASE"),
        (refused, noticed, "REFUSAL_BEFORE_DEFECT"),
        (complained, bought, "PRIOR_COMPLAINT_BEFORE_PURCHASE"),
        (complained, noticed, "PRIOR_COMPLAINT_BEFORE_DEFECT"),
        (replied, complained, "RESPONSE_BEFORE_COMPLAINT"),
    ]
    expected += [
        code
        for later, earlier, code in pairs
        if later is not None and earlier is not None and later < earlier
    ]
    assert codes(case) == expected