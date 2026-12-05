"""Tests for the three-valued limitation rule (build plan, section 3).

Unit tests use real ``limitation.yaml`` (a local file) and in-memory cases; they
never touch the network or a model. Property tests use Hypothesis.
"""

from datetime import date, datetime
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from pukar.config_loader import LimitationConfig, load_limitation
from pukar.rules.limitation import LIMITATION_RESULT_KEYS, add_years, check_limitation
from pukar.schema.case import Case
from pukar.schema.common import Status

REFERENCE = date(2026, 11, 21)
UNCERTAIN: dict[str, Any] = {"status": "UNCERTAIN"}


@pytest.fixture(scope="module")
def config() -> LimitationConfig:
    return load_limitation()


def make_case(
    *,
    reference: date = REFERENCE,
    purchase: Any = None,
    defect: Any = None,
    refusal: Any = None,
    ongoing: Any = None,
    prior_complaints: list[dict[str, Any]] | None = None,
) -> Case:
    """Build a minimal Case. ``None`` means the field is MISSING."""
    return Case.model_validate(
        {
            "meta": {
                "case_id": "test-case",
                "language": "hinglish",
                "reference_date": reference,
                "created_at": datetime(2026, 11, 21, 10, 0),
            },
            "purchase": {"date": purchase},
            "defect_or_deficiency": {"first_noticed_date": defect, "ongoing": ongoing},
            "refusal_or_inaction": {"date": refusal},
            "prior_complaints": prior_complaints or [],
        }
    )


# Build plan section 3.2 (reference date 2026-11-21). The leap-day row has its own tests.
REQUIRED_CASES = [
    pytest.param(
        {"purchase": date(2025, 3, 15), "refusal": date(2026, 10, 28)},
        Status.WITHIN,
        "WITHIN_PERIOD",
        {"earliest_deadline": date(2027, 3, 15)},
        id="clearly-in-time",
    ),
    pytest.param(
        {"purchase": date(2023, 2, 5), "refusal": date(2024, 3, 20)},
        Status.LIKELY_BARRED,
        "PERIOD_EXPIRED",
        {"latest_deadline": date(2026, 3, 20)},
        id="clearly-late",
    ),
    pytest.param(
        {
            "purchase": date(2024, 1, 1),
            "defect": date(2024, 1, 10),
            "refusal": date(2026, 10, 27),
        },
        Status.NEEDS_REVIEW,
        "AMBIGUOUS_START_DATE",
        {"earliest_deadline": date(2026, 1, 1), "latest_deadline": date(2028, 10, 27)},
        id="ambiguous",
    ),
    pytest.param(
        {"refusal": date(2026, 10, 27)},
        Status.NEEDS_REVIEW,
        "MISSING_PURCHASE_DATE",
        {},
        id="missing-purchase-date",
    ),
    pytest.param(
        {"purchase": date(2024, 11, 21)},
        Status.WITHIN,
        "WITHIN_PERIOD",
        {"earliest_deadline": date(2026, 11, 21)},
        id="boundary-deadline-equals-reference",
    ),
    pytest.param(
        {"purchase": date(2023, 2, 5)},
        Status.NEEDS_REVIEW,
        "MISSING_LATER_EVENT",
        {"earliest_deadline": date(2025, 2, 5)},
        id="late-but-unasked",
    ),
]


@pytest.mark.parametrize(("kwargs", "status", "reason", "evidence"), REQUIRED_CASES)
def test_required_cases(
    config: LimitationConfig,
    kwargs: dict[str, Any],
    status: Status,
    reason: str,
    evidence: dict[str, date],
) -> None:
    result = check_limitation(make_case(**kwargs), config)
    assert result.status is status
    assert result.reason_code == reason
    for key, expected in evidence.items():
        assert result.evidence[key] == expected


@pytest.mark.parametrize(("kwargs", "status", "reason", "evidence"), REQUIRED_CASES)
def test_every_result_has_required_parts(
    config: LimitationConfig,
    kwargs: dict[str, Any],
    status: Status,
    reason: str,
    evidence: dict[str, date],
) -> None:
    result = check_limitation(make_case(**kwargs), config)
    assert result.rule == "limitation"
    assert result.key in LIMITATION_RESULT_KEYS
    assert result.message
    assert result.evidence["reference_date"] == REFERENCE
    assert result.legal_basis == config.legal_basis
    assert result.next_actions == ()


def test_leap_day_convention() -> None:
    assert add_years(date(2024, 2, 29), 2) == date(2026, 2, 28)
    assert add_years(date(2024, 2, 29), 4) == date(2028, 2, 29)


def test_leap_day_last_day_in_time(config: LimitationConfig) -> None:
    case = make_case(reference=date(2026, 2, 28), purchase=date(2024, 2, 29))
    result = check_limitation(case, config)
    assert result.status is Status.WITHIN
    assert result.evidence["earliest_deadline"] == date(2026, 2, 28)


def test_leap_day_day_after_deadline(config: LimitationConfig) -> None:
    case = make_case(reference=date(2026, 3, 1), purchase=date(2024, 2, 29))
    result = check_limitation(case, config)
    assert result.status is not Status.WITHIN
    assert result.evidence["earliest_deadline"] == date(2026, 2, 28)


def test_uncertain_purchase_date_is_not_used(config: LimitationConfig) -> None:
    result = check_limitation(make_case(purchase=UNCERTAIN), config)
    assert result.reason_code == "MISSING_PURCHASE_DATE"
    assert result.evidence["purchase_date_status"] == "UNCERTAIN"


def test_uncertain_later_event_asks_instead_of_barring(config: LimitationConfig) -> None:
    case = make_case(purchase=date(2023, 2, 5), refusal=UNCERTAIN)
    result = check_limitation(case, config)
    assert result.status is Status.NEEDS_REVIEW
    assert result.reason_code == "MISSING_LATER_EVENT"


def test_continuing_defect_is_referred_not_barred(config: LimitationConfig) -> None:
    case = make_case(purchase=date(2023, 2, 5), ongoing=True)
    result = check_limitation(case, config)
    assert result.status is Status.NEEDS_REVIEW
    assert result.reason_code == "CONTINUING_DEFECT"


def test_not_ongoing_and_no_later_event_still_asks(config: LimitationConfig) -> None:
    case = make_case(purchase=date(2023, 2, 5), ongoing=False)
    result = check_limitation(case, config)
    assert result.reason_code == "MISSING_LATER_EVENT"


def test_not_ongoing_with_recorded_later_event_is_barred(config: LimitationConfig) -> None:
    case = make_case(purchase=date(2023, 2, 5), refusal=date(2024, 3, 20), ongoing=False)
    result = check_limitation(case, config)
    assert result.status is Status.LIKELY_BARRED
    assert "sufficient cause" in result.message


def test_prior_complaint_response_can_move_latest_start(config: LimitationConfig) -> None:
    case = make_case(
        purchase=date(2023, 2, 5),
        prior_complaints=[
            {"date": date(2023, 6, 1), "response_date": date(2025, 12, 1)},
        ],
    )
    result = check_limitation(case, config)
    assert result.reason_code == "AMBIGUOUS_START_DATE"
    assert result.evidence["latest_start"] == date(2025, 12, 1)
    assert result.evidence["latest_start_source"] == "response to prior complaint 1"


def test_reference_date_is_injected(config: LimitationConfig) -> None:
    purchase = date(2024, 6, 1)
    early = check_limitation(make_case(reference=date(2026, 5, 31), purchase=purchase), config)
    late = check_limitation(make_case(reference=date(2026, 6, 2), purchase=purchase), config)
    assert early.status is Status.WITHIN
    assert late.status is not Status.WITHIN


def test_period_comes_from_config(config: LimitationConfig) -> None:
    case = make_case(purchase=date(2024, 1, 1))
    assert check_limitation(case, config).status is not Status.WITHIN
    three_years = config.model_copy(update={"period_years": 3})
    result = check_limitation(case, three_years)
    assert result.status is Status.WITHIN
    assert result.evidence["earliest_deadline"] == date(2027, 1, 1)


# ---------------------------------------------------------------------------
# Property tests (Hypothesis)
# ---------------------------------------------------------------------------

any_date = st.dates(min_value=date(2000, 1, 1), max_value=date(2040, 12, 31))
optional_date = st.none() | any_date
optional_bool = st.none() | st.booleans()


@settings(max_examples=200, deadline=None)
@given(
    reference=any_date,
    purchase=optional_date,
    defect=optional_date,
    refusal=optional_date,
    ongoing=optional_bool,
)
def test_property_never_crashes_and_stays_consistent(
    config: LimitationConfig,
    reference: date,
    purchase: date | None,
    defect: date | None,
    refusal: date | None,
    ongoing: bool | None,
) -> None:
    case = make_case(
        reference=reference, purchase=purchase, defect=defect, refusal=refusal, ongoing=ongoing
    )
    result = check_limitation(case, config)
    assert result.key in LIMITATION_RESULT_KEYS
    assert result.next_actions == ()
    if purchase is None:
        assert result.reason_code == "MISSING_PURCHASE_DATE"
    else:
        assert result.evidence["earliest_start"] <= result.evidence["latest_start"]
        assert result.evidence["earliest_deadline"] <= result.evidence["latest_deadline"]
        if result.status is Status.WITHIN:
            assert result.evidence["earliest_deadline"] >= reference


@settings(max_examples=200, deadline=None)
@given(
    reference_a=any_date,
    reference_b=any_date,
    purchase=optional_date,
    defect=optional_date,
    refusal=optional_date,
    ongoing=optional_bool,
)
def test_property_monotonic_in_reference_date(
    config: LimitationConfig,
    reference_a: date,
    reference_b: date,
    purchase: date | None,
    defect: date | None,
    refusal: date | None,
    ongoing: bool | None,
) -> None:
    """If a case is WITHIN at a later date, it is WITHIN at every earlier date."""
    earlier, later = sorted((reference_a, reference_b))
    fields: dict[str, Any] = {
        "purchase": purchase,
        "defect": defect,
        "refusal": refusal,
        "ongoing": ongoing,
    }
    at_later = check_limitation(make_case(reference=later, **fields), config)
    at_earlier = check_limitation(make_case(reference=earlier, **fields), config)
    if at_later.status is Status.WITHIN:
        assert at_earlier.status is Status.WITHIN


@settings(max_examples=200, deadline=None)
@given(start=any_date, years=st.integers(min_value=1, max_value=10))
def test_property_add_years_never_goes_backwards(start: date, years: int) -> None:
    deadline = add_years(start, years)
    assert deadline > start
    assert deadline.year == start.year + years
