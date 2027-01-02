"""Tests for Hindi and Hinglish number parsing (build plan, Step 3.1).

Expected values are typed into this file by hand, as an independent check on the
tables in the module. No network or model is used.
"""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from pukar.normalize.numbers_hi import parse_number, to_ascii_digits

DIGITS = [
    ("25", 25),
    ("42000", 42000),
    ("42,000", 42000),
    ("1,50,000", 150000),  # Indian grouping
    ("1,500,000", 1500000),  # Western grouping
    ("४२,०००", 42000),
    ("42k", 42000),
    ("5hazaar", 5000),
    ("2.5 lakh", 250000),
    ("1.5 crore", 15000000),
]

WORDS = [
    ("shunya", 0),
    ("saat", 7),
    ("unnis", 19),
    ("pachees", 25),
    ("untees", 29),
    ("paintis", 35),
    ("bayalis", 42),
    ("pachpan", 55),
    ("saath", 60),
    ("unhattar", 69),
    ("pachhattar", 75),
    ("unasi", 79),
    ("navasi", 89),
    ("ninyanve", 99),
    ("सात", 7),
    ("उन्नीस", 19),
    ("पच्चीस", 25),
    ("बयालीस", 42),
    ("अड़सठ", 68),
    ("निन्यानवे", 99),
]

MULTIPLIED = [
    ("bayalis hazaar", 42000),
    ("Bayalis Hazaar", 42000),
    ("बयालीस हज़ार", 42000),
    ("बयालीस हजार", 42000),  # without nukta
    ("पाँच सौ", 500),
    ("पांच सौ", 500),  # anusvara spelling
    ("pachees sau", 2500),
    ("ek sau pachas hazaar", 150000),
    ("do lakh bayalis hazaar paanch sau", 242500),
    ("do hazaar pachas", 2050),
    ("ek crore", 10000000),
    ("paanch sau crore", 5000000000),
    ("hazaar", 1000),
    ("sau", 100),
]

FRACTIONS = [
    ("dedh lakh", 150000),
    ("डेढ़ लाख", 150000),
    ("dhai hazaar", 2500),
    ("अढ़ाई सौ", 250),
    ("aadha lakh", 50000),
    ("sava lakh", 125000),
    ("सवा लाख", 125000),
    ("sawa do lakh", 225000),
    ("sawa 3 lakh", 325000),
    ("paune lakh", 75000),
    ("paune do lakh", 175000),
    ("sadhe saat hazaar", 7500),
    ("साढ़े तीन सौ", 350),
    ("sadhe ३ lakh", 350000),
]

ENGLISH = [
    ("twenty-five thousand", 25000),
    ("forty two thousand", 42000),
    ("one hundred twenty", 120),
    ("one lakh and fifty thousand", 150000),
    ("do hazaar aur paanch sau", 2500),
]

REJECTED = [
    "",
    "   ",
    "kuch hazaar",
    "bayalis hazaar rupaye",  # currency words belong to normalize.money
    "42000/-",
    "-42",
    "4,2000",
    "1.2.3",
    "²",
    "2.5",  # not a whole number
    "dedh",
    "sadhe do",  # "dhai" is the word for 2.5
    "sawa ek lakh",
    "sawa 1,000 lakh",
    "sath hazaar",  # 7 or 60
    "do chaar hazaar",  # "a few thousand"
    "do aur teen",
    "ek lakh aur",
    "lakh hazaar",
    "hazaar lakh",
    "do hazaar teen hazaar",
    "hazaar 42000",
    "do lakh pachas",  # often meant as 2,50,000
    "ek crore bees",
]


@pytest.mark.parametrize(("phrase", "expected"), DIGITS + WORDS + MULTIPLIED + FRACTIONS + ENGLISH)
def test_parses_number_phrase(phrase: str, expected: int) -> None:
    result = parse_number(phrase)
    assert result == expected
    assert type(result) is int


@pytest.mark.parametrize("phrase", REJECTED)
def test_returns_none_instead_of_guessing(phrase: str) -> None:
    assert parse_number(phrase) is None


def test_to_ascii_digits_changes_only_digits() -> None:
    assert to_ascii_digits("४२,००० का AC") == "42,000 का AC"


@given(st.text())
def test_any_text_gives_int_or_none(text: str) -> None:
    result = parse_number(text)
    assert result is None or type(result) is int


@given(st.integers(min_value=0, max_value=10**12))
def test_plain_digits_round_trip(number: int) -> None:
    assert parse_number(str(number)) == number
    assert parse_number(f"{number:,}") == number
