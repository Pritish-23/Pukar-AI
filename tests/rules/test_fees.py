"""Tests for the complaint-fee rule (build plan, section 3.3).

Unit tests use the real ``fees.yaml`` (a local file) and in-memory cases; they
never touch the network or a model. The expected fee table is typed into this
file on purpose, as an independent check on the YAML. Property tests use
Hypothesis.
"""

import ast
import inspect
from datetime import datetime
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from pukar.config_loader import FeesConfig, FeeSlab, load_fees
from pukar.rules import fees as fees_module
from pukar.rules.fees import (
    FEE_RESULT_KEYS,
    _range_text,
    check_complaint_fee,
    find_fee_slab,
)
from pukar.rules.jurisdiction import MISSING_CONSIDERATION_PAID
from pukar.schema.case import Case, Tracked
from pukar.schema.common import Status

CONFIG = load_fees()

LAKH = Decimal(100_000)
CRORE = Decimal(10_000_000)
PAISA = Decimal("0.01")
UNCERTAIN: dict[str, Any] = {"status": "UNCERTAIN"}

# Gazette table (G.S.R. 606(E), 2023), typed here independently of fees.yaml:
# (upper limit inclusive, fee). Above the last limit the fee is TOP_FEE.
SLAB_TABLE: list[tuple[Decimal, Decimal]] = [
    (5 * LAKH, Decimal(0)),
    (10 * LAKH, Decimal(200)),
    (20 * LAKH, Decimal(400)),
    (50 * LAKH, Decimal(1000)),
    (1 * CRORE, Decimal(2000)),
    (2 * CRORE, Decimal(2500)),
    (4 * CRORE, Decimal(3000)),
    (6 * CRORE, Decimal(4000)),
    (8 * CRORE, Decimal(5000)),
    (10 * CRORE, Decimal(6000)),
]
TOP_FEE = Decimal(7500)


def expected_fee_and_slab(amount: Decimal) -> tuple[Decimal, int]:
    """Independent oracle: (fee, slab number) for an amount paid."""
    for slab_no, (upper, fee) in enumerate(SLAB_TABLE, start=1):
        if amount <= upper:
            return fee, slab_no
    return TOP_FEE, len(SLAB_TABLE) + 1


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


def _boundary_cases() -> list[Any]:
    cases: list[Any] = [
        pytest.param(Decimal(0), Decimal(0), 1, id="zero"),
        pytest.param(Decimal(42_000), Decimal(0), 1, id="ac-example"),
        pytest.param(Decimal(750_000), Decimal(200), 2, id="7-50-lakh"),
        pytest.param(100 * CRORE, TOP_FEE, 11, id="100-crore"),
    ]
    for slab_no, (upper, fee) in enumerate(SLAB_TABLE, start=1):
        next_fee = SLAB_TABLE[slab_no][1] if slab_no < len(SLAB_TABLE) else TOP_FEE
        cases.append(pytest.param(upper, fee, slab_no, id=f"slab-{slab_no}-top-inclusive"))
        cases.append(
            pytest.param(upper + PAISA, next_fee, slab_no + 1, id=f"slab-{slab_no}-plus-1-paisa")
        )
    return cases


@pytest.mark.parametrize(("amount", "fee", "slab_no"), _boundary_cases())
def test_boundaries(amount: Decimal, fee: Decimal, slab_no: int) -> None:
    result = check_complaint_fee(make_case(amount), CONFIG)
    assert result.status is Status.OK
    assert result.reason_code == ("NO_FEE" if fee == 0 else "FEE_PAYABLE")
    assert result.evidence["fee"] == fee
    assert result.evidence["fee_slab"] == slab_no
    assert result.evidence["consideration_paid"] == amount
    assert result.key in FEE_RESULT_KEYS


def test_slab_table_in_this_file_matches_the_config() -> None:
    """Guard: the typed table and fees.yaml describe the same 11 slabs."""
    assert len(CONFIG.slabs) == len(SLAB_TABLE) + 1
    for slab, (upper, fee) in zip(CONFIG.slabs, SLAB_TABLE, strict=False):
        assert slab.max_inclusive == upper
        assert slab.fee == fee
    assert CONFIG.slabs[-1].max_inclusive is None
    assert CONFIG.slabs[-1].fee == TOP_FEE


@pytest.mark.parametrize("amount", [None, UNCERTAIN])
def test_missing_or_uncertain_amount_asks_instead_of_guessing(amount: Any) -> None:
    result = check_complaint_fee(make_case(amount), CONFIG)
    assert result.status is Status.NEEDS_REVIEW
    assert result.reason_code == MISSING_CONSIDERATION_PAID
    assert "fee" not in result.evidence
    assert result.key in FEE_RESULT_KEYS


def test_uncertain_amount_with_a_value_is_still_not_used() -> None:
    case = make_case(None)
    case.purchase.consideration_paid = Tracked.uncertain(Decimal(60 * LAKH))
    result = check_complaint_fee(case, CONFIG)
    assert result.reason_code == MISSING_CONSIDERATION_PAID
    assert result.evidence["consideration_paid_status"] == "UNCERTAIN"


def test_result_carries_evidence_and_legal_basis_from_config() -> None:
    result = check_complaint_fee(make_case(Decimal(750_000)), CONFIG)
    assert result.rule == "complaint_fee"
    fee = result.evidence["fee"]
    assert isinstance(fee, Decimal)
    assert result.evidence["fee_table_version"] == CONFIG.version
    assert result.evidence["fee_table_verified_on"] == CONFIG.verified_on
    assert result.legal_basis == (CONFIG.rule_name, CONFIG.notification)
    assert result.next_actions == ()


def test_message_for_a_nil_fee() -> None:
    result = check_complaint_fee(make_case(Decimal(42_000)), CONFIG)
    assert "Rs 42,000" in result.message
    assert "slab 1: up to Rs 5,00,000" in result.message
    assert "shows no fee payable." in result.message
    assert "not on the compensation you ask for" in result.message
    assert f"checked on {CONFIG.verified_on:%d %B %Y}" in result.message
    assert "please confirm the amount shown when you file" in result.message


def test_message_for_a_middle_slab() -> None:
    result = check_complaint_fee(make_case(Decimal(750_000)), CONFIG)
    assert "Rs 7,50,000" in result.message
    assert "slab 2: above Rs 5,00,000 and up to Rs 10,00,000" in result.message
    assert "shows a fee of Rs 200." in result.message


def test_message_for_the_open_ended_top_slab() -> None:
    result = check_complaint_fee(make_case(15 * CRORE), CONFIG)
    assert "slab 11: above Rs 10,00,00,000" in result.message
    assert "shows a fee of Rs 7,500." in result.message


def test_message_for_missing_amount() -> None:
    result = check_complaint_fee(make_case(None), CONFIG)
    assert "missing or unclear" in result.message
    assert "how much you paid" in result.message


def test_messages_make_no_prediction() -> None:
    forbidden = ("will win", "will succeed", "your complaint will", "you will get")
    for amount in (None, Decimal(0), Decimal(750_000), 15 * CRORE):
        text = check_complaint_fee(make_case(amount), CONFIG).message.lower()
        for phrase in forbidden:
            assert phrase not in text


def test_claim_amount_is_not_used() -> None:
    modest = check_complaint_fee(make_case(Decimal(42_000)), CONFIG)
    huge_claim = check_complaint_fee(make_case(Decimal(42_000), claim=5 * CRORE), CONFIG)
    assert huge_claim.reason_code == modest.reason_code == "NO_FEE"
    assert huge_claim.evidence["fee"] == modest.evidence["fee"] == Decimal(0)


def test_result_keys_are_three_distinct_outcomes() -> None:
    assert len(FEE_RESULT_KEYS) == 3
    assert len(set(FEE_RESULT_KEYS)) == 3
    assert f"NEEDS_REVIEW/{MISSING_CONSIDERATION_PAID}" in FEE_RESULT_KEYS


def test_float_amount_is_rejected_at_the_schema() -> None:
    with pytest.raises(ValueError, match="float"):
        make_case(42_000.5)


def test_no_float_in_rule_module() -> None:
    """Money rule: no float literals or ``float`` names in the rule's source."""
    tree = ast.parse(inspect.getsource(fees_module))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant):
            assert not isinstance(node.value, float)
        if isinstance(node, ast.Name):
            assert node.id != "float"


def test_find_fee_slab_raises_on_corrupted_config() -> None:
    broken: FeesConfig = CONFIG.model_copy(update={"slabs": CONFIG.slabs[:2]})
    with pytest.raises(ValueError, match="no fee slab"):
        find_fee_slab(20 * LAKH, broken)


def test_range_text_for_a_slab_with_no_bounds() -> None:
    slab = FeeSlab(sl_no=1, fee=Decimal(0))
    assert _range_text(slab) == "any amount"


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


@settings(max_examples=200, deadline=None)
@given(amount=amounts)
def test_property_matches_independent_oracle(amount: Decimal) -> None:
    result = check_complaint_fee(make_case(amount), CONFIG)
    expected_fee, expected_slab = expected_fee_and_slab(amount)
    assert result.evidence["fee"] == expected_fee
    assert result.evidence["fee_slab"] == expected_slab


@settings(max_examples=200, deadline=None)
@given(first=amounts, second=amounts)
def test_property_fee_never_decreases_as_amount_grows(first: Decimal, second: Decimal) -> None:
    low, high = sorted((first, second))
    low_slab = find_fee_slab(low, CONFIG)
    high_slab = find_fee_slab(high, CONFIG)
    assert low_slab.sl_no <= high_slab.sl_no
    assert low_slab.fee <= high_slab.fee


@settings(max_examples=200, deadline=None)
@given(amount=st.none() | amounts)
def test_property_never_crashes_and_money_stays_decimal(amount: Decimal | None) -> None:
    result = check_complaint_fee(make_case(amount), CONFIG)
    assert result.key in FEE_RESULT_KEYS
    assert result.next_actions == ()
    for value in result.evidence.values():
        assert not isinstance(value, float)
    if amount is None:
        assert result.status is Status.NEEDS_REVIEW
    else:
        fee = result.evidence["fee"]
        assert isinstance(fee, Decimal)
        assert isinstance(result.evidence["consideration_paid"], Decimal)
        assert (result.reason_code == "NO_FEE") == (fee == 0)
