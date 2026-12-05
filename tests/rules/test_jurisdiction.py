"""Tests for the pecuniary-jurisdiction rule (build plan, sections 2 and 3.3).

Unit tests use the real ``jurisdiction.yaml`` (a local file) and in-memory
cases; they never touch the network or a model. Property tests use Hypothesis.

Note: ``RuleResult.evidence`` stores the tier as a plain string, so tiers are
compared with ``==`` (``Tier`` is a ``StrEnum``), never with ``is``.
"""

import ast
import inspect
from datetime import datetime
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from pukar.config_loader import JurisdictionConfig, TierBand, load_jurisdiction
from pukar.rules import jurisdiction as jurisdiction_module
from pukar.rules.jurisdiction import (
    TIER_RESULT_KEYS,
    _range_text,
    check_pecuniary_jurisdiction,
    determine_tier,
    format_rupees,
)
from pukar.schema.case import Case, Tracked
from pukar.schema.common import Status, Tier

LAKH = Decimal(100_000)
CRORE = Decimal(10_000_000)
PAISA = Decimal("0.01")
UNCERTAIN: dict[str, Any] = {"status": "UNCERTAIN"}

TIER_ORDER = {Tier.DISTRICT: 0, Tier.STATE: 1, Tier.NATIONAL: 2}


@pytest.fixture(scope="module")
def config() -> JurisdictionConfig:
    return load_jurisdiction()


def make_case(amount: Any = None, *, claim: Any = None) -> Case:
    """Build a minimal Case. ``None`` means the field is MISSING."""
    data: dict[str, Any] = {
        "meta": {
            "case_id": "test-case",
            "language": "hinglish",
            "reference_date": "2026-11-21",
            "created_at": datetime(2026, 11, 21, 10, 0),
        },
        "purchase": {"consideration_paid": amount},
    }
    if claim is not None:
        data["relief_sought"] = [{"type": "COMPENSATION", "amount": claim}]
    return Case.model_validate(data)


# Expected tiers are typed here on purpose: an independent check on the YAML.
BOUNDARY_CASES = [
    pytest.param(Decimal(0), Tier.DISTRICT, id="zero"),
    pytest.param(Decimal(42_000), Tier.DISTRICT, id="ac-example"),
    pytest.param(50 * LAKH - PAISA, Tier.DISTRICT, id="50-lakh-minus-1-paisa"),
    pytest.param(50 * LAKH, Tier.DISTRICT, id="exactly-50-lakh"),
    pytest.param(50 * LAKH + PAISA, Tier.STATE, id="50-lakh-plus-1-paisa"),
    pytest.param(2 * CRORE - PAISA, Tier.STATE, id="2-crore-minus-1-paisa"),
    pytest.param(2 * CRORE, Tier.STATE, id="exactly-2-crore"),
    pytest.param(2 * CRORE + PAISA, Tier.NATIONAL, id="2-crore-plus-1-paisa"),
    pytest.param(100 * CRORE, Tier.NATIONAL, id="100-crore"),
]


@pytest.mark.parametrize(("amount", "expected"), BOUNDARY_CASES)
def test_boundaries(config: JurisdictionConfig, amount: Decimal, expected: Tier) -> None:
    result = check_pecuniary_jurisdiction(make_case(amount), config)
    assert result.status is Status.OK
    assert result.reason_code == f"TIER_{expected.value}"
    assert result.evidence["tier"] == expected
    assert result.evidence["consideration_paid"] == amount
    assert result.key in TIER_RESULT_KEYS


@pytest.mark.parametrize("amount", [None, UNCERTAIN])
def test_missing_or_uncertain_amount_asks_instead_of_guessing(
    config: JurisdictionConfig, amount: Any
) -> None:
    result = check_pecuniary_jurisdiction(make_case(amount), config)
    assert result.status is Status.NEEDS_REVIEW
    assert result.reason_code == "MISSING_CONSIDERATION_PAID"
    assert "tier" not in result.evidence
    assert result.key in TIER_RESULT_KEYS


def test_uncertain_amount_with_a_value_is_still_not_used(config: JurisdictionConfig) -> None:
    case = make_case(None)
    case.purchase.consideration_paid = Tracked.uncertain(Decimal(60 * LAKH))
    result = check_pecuniary_jurisdiction(case, config)
    assert result.reason_code == "MISSING_CONSIDERATION_PAID"
    assert result.evidence["consideration_paid_status"] == "UNCERTAIN"


def test_result_carries_evidence_and_legal_basis_from_config(config: JurisdictionConfig) -> None:
    result = check_pecuniary_jurisdiction(make_case(60 * LAKH), config)
    state_band = config.tiers[1]
    assert result.rule == "pecuniary_jurisdiction"
    assert result.evidence["tier_rule"] == state_band.rule
    assert result.evidence["lower_bound_exclusive"] == 50 * LAKH
    assert result.evidence["upper_bound_inclusive"] == 2 * CRORE
    assert result.legal_basis == (
        config.rule_name,
        f"{state_band.rule}: {state_band.statutory_basis}",
    )
    assert result.next_actions == ()


def test_open_ended_bands_have_one_bound_only(config: JurisdictionConfig) -> None:
    district = check_pecuniary_jurisdiction(make_case(Decimal(1000)), config)
    national = check_pecuniary_jurisdiction(make_case(3 * CRORE), config)
    assert "lower_bound_exclusive" not in district.evidence
    assert district.evidence["upper_bound_inclusive"] == 50 * LAKH
    assert national.evidence["lower_bound_exclusive"] == 2 * CRORE
    assert "upper_bound_inclusive" not in national.evidence


def test_message_names_the_tier_and_the_amount_paid(config: JurisdictionConfig) -> None:
    result = check_pecuniary_jurisdiction(make_case(Decimal(42_000)), config)
    assert "Rs 42,000" in result.message
    assert "District" in result.message
    assert "not by the compensation" in result.message


def test_claim_amount_is_not_used(config: JurisdictionConfig) -> None:
    modest = check_pecuniary_jurisdiction(make_case(Decimal(42_000)), config)
    huge_claim = check_pecuniary_jurisdiction(
        make_case(Decimal(42_000), claim=Decimal(5 * CRORE)), config
    )
    assert huge_claim.reason_code == modest.reason_code == "TIER_DISTRICT"


def test_float_amount_is_rejected_at_the_schema() -> None:
    with pytest.raises(ValueError, match="float"):
        make_case(42_000.5)


def test_no_float_in_rule_module() -> None:
    """Money rule: no float literals or ``float`` names in the rule's source."""
    tree = ast.parse(inspect.getsource(jurisdiction_module))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant):
            assert not isinstance(node.value, float)
        if isinstance(node, ast.Name):
            assert node.id != "float"


def test_determine_tier_raises_on_corrupted_config(config: JurisdictionConfig) -> None:
    broken = config.model_copy(update={"tiers": (config.tiers[0],)})
    with pytest.raises(ValueError, match="no tier band"):
        determine_tier(60 * LAKH, broken)


def test_range_text_for_a_band_with_no_bounds() -> None:
    band = TierBand(tier=Tier.DISTRICT, rule="Rule X", statutory_basis="Test basis")
    assert _range_text(band) == "any amount"


@pytest.mark.parametrize(
    ("amount", "expected"),
    [
        ("0", "0"),
        ("999", "999"),
        ("1000", "1,000"),
        ("42000", "42,000"),
        ("100000", "1,00,000"),
        ("5000000", "50,00,000"),
        ("20000000", "2,00,00,000"),
        ("1234.5", "1,234.50"),
        ("5000000.01", "50,00,000.01"),
        ("123456789", "12,34,56,789"),
    ],
)
def test_format_rupees(amount: str, expected: str) -> None:
    assert format_rupees(Decimal(amount)) == expected


# ---------------------------------------------------------------------------
# Property tests (Hypothesis)
# ---------------------------------------------------------------------------

amounts = st.decimals(
    min_value=Decimal(0),
    max_value=Decimal(10) ** 12,
    places=2,
    allow_nan=False,
    allow_infinity=False,
)


def expected_tier(amount: Decimal) -> Tier:
    """Independent oracle for the 2021 Rules thresholds (written separately from the code)."""
    if amount <= 50 * LAKH:
        return Tier.DISTRICT
    if amount <= 2 * CRORE:
        return Tier.STATE
    return Tier.NATIONAL


@settings(max_examples=200, deadline=None)
@given(amount=amounts)
def test_property_matches_independent_oracle(amount: Decimal) -> None:
    result = check_pecuniary_jurisdiction(make_case(amount), load_jurisdiction())
    assert result.evidence["tier"] == expected_tier(amount)


@settings(max_examples=200, deadline=None)
@given(first=amounts, second=amounts)
def test_property_tier_is_monotonic_in_amount(first: Decimal, second: Decimal) -> None:
    config = load_jurisdiction()
    low, high = sorted((first, second))
    low_tier = determine_tier(low, config).tier
    high_tier = determine_tier(high, config).tier
    assert TIER_ORDER[low_tier] <= TIER_ORDER[high_tier]


@settings(max_examples=200, deadline=None)
@given(amount=st.none() | amounts)
def test_property_never_crashes_and_money_stays_decimal(amount: Decimal | None) -> None:
    result = check_pecuniary_jurisdiction(make_case(amount), load_jurisdiction())
    assert result.key in TIER_RESULT_KEYS
    assert result.next_actions == ()
    for value in result.evidence.values():
        assert not isinstance(value, float)
    if amount is not None:
        assert isinstance(result.evidence["consideration_paid"], Decimal)


@settings(max_examples=200, deadline=None)
@given(amount=amounts)
def test_property_format_rupees_round_trips(amount: Decimal) -> None:
    formatted = format_rupees(amount)
    assert Decimal(formatted.replace(",", "")) == amount.quantize(PAISA)
