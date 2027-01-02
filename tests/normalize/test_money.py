"""Tests for spoken and written rupee amounts (build plan, Step 3.2).

Expected values are typed into this file by hand. No network or model is used.
"""

from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from pukar.normalize.money import parse_amount

WRITTEN = [
    ("42000", "42000"),
    ("42,000", "42000"),
    ("1,50,000", "150000"),
    ("Rs 42000", "42000"),
    ("Rs. 42,000/-", "42000"),
    ("Rs.42,000", "42000"),
    ("rs42000", "42000"),
    ("42000rs", "42000"),
    ("₹1,50,000", "150000"),
    ("₹ 2 crore", "20000000"),
    ("INR 500.50", "500.50"),
    ("42,000/- only", "42000"),
    ("42,000.", "42000"),  # full stop at the end of a sentence
    ("42000 rupees only", "42000"),
    ("rs 42k", "42000"),
    ("रु. ४२,०००", "42000"),
    ("रु.500", "500"),
    ("0", "0"),
]

SPOKEN = [
    ("bayalis hazaar", "42000"),
    ("bayalis hazaar ka", "42000"),
    ("bayalis hazaar rupaye", "42000"),
    ("sirf 500 rupaye", "500"),
    ("dedh lakh rupaye mein", "150000"),
    ("sava lakh ki", "125000"),
    ("2.5 lakh", "250000"),
    ("dhai hazaar ke", "2500"),
    ("pachas lakh rupaye", "5000000"),
    ("rupees forty two thousand only", "42000"),
    ("बयालीस हज़ार रुपये", "42000"),
    ("डेढ़ लाख रुपए का", "150000"),
    ("42000 रुपए का।", "42000"),
]

REJECTED = [
    "",
    "rupaye",
    "Rs.",
    "lagbhag 40 hazaar",  # rough amount
    "40 hazaar tak",  # upper limit, not an amount
    "30-40 hazaar",  # range
    "do chaar hazaar",
    "do lakh pachas",
    "$500",
    "500 dollars",
    "-500",
    ".50",
    "500.555",  # more than two decimal places
    "25 din",
    "500 rupaye 50",
    "42,000 ka AC",  # a sentence, not an amount phrase
    "42000 ke paise",
]


@pytest.mark.parametrize(("phrase", "expected"), WRITTEN + SPOKEN)
def test_parses_amount_phrase(phrase: str, expected: str) -> None:
    result = parse_amount(phrase)
    assert type(result) is Decimal
    assert result == Decimal(expected)


@pytest.mark.parametrize("phrase", REJECTED)
def test_returns_none_instead_of_guessing(phrase: str) -> None:
    assert parse_amount(phrase) is None


@given(st.text())
def test_any_text_gives_decimal_or_none(text: str) -> None:
    result = parse_amount(text)
    assert result is None or (type(result) is Decimal and result >= 0)


@given(st.decimals(min_value=0, max_value=10**10, places=2))
def test_written_rupees_and_paise_round_trip(amount: Decimal) -> None:
    assert parse_amount(f"Rs. {amount:,}/-") == amount
