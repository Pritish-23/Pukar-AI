"""Tests for absolute and relative dates (build plan, Step 3.3).

Every test passes a fixed reference date, and expected values are typed into this
file by hand. No network, model or system clock is used.
"""

from datetime import date, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st

from pukar.normalize.dates import parse_date
from pukar.schema.common import FieldStatus

REFERENCE = date(2026, 11, 21)

FULL_DATES = [
    ("2026-03-15", date(2026, 3, 15)),
    ("15/03/2025", date(2025, 3, 15)),
    ("05/03/2025", date(2025, 3, 5)),  # day first
    ("15-3-25", date(2025, 3, 15)),
    ("15.03.2025", date(2025, 3, 15)),
    ("15 March 2025", date(2025, 3, 15)),
    ("15th March, 2025", date(2025, 3, 15)),
    ("March 15, 2025", date(2025, 3, 15)),
    ("15 मार्च 2025", date(2025, 3, 15)),
    ("१५ फ़रवरी २०२५", date(2025, 2, 15)),
    ("5 सितम्बर 2025 को", date(2025, 9, 5)),
    ("on 2 jan 2026", date(2026, 1, 2)),
    ("10 tareekh march 2026 ko", date(2026, 3, 10)),
    ("29 feb 2024", date(2024, 2, 29)),
    ("21/11/2026", REFERENCE),  # the reference date itself is not "future"
]

RELATIVE = [
    ("aaj", REFERENCE),
    ("आज", REFERENCE),
    ("yesterday", date(2026, 11, 20)),
    ("beete kal", date(2026, 11, 20)),
    ("25 din se", date(2026, 10, 27)),
    ("25 din se.", date(2026, 10, 27)),
    ("२५ दिन से", date(2026, 10, 27)),
    ("pachees din pehle", date(2026, 10, 27)),
    ("pichhle 25 din se", date(2026, 10, 27)),
    ("aaj se 10 din pehle", date(2026, 11, 11)),
    ("दस दिनों से", date(2026, 11, 11)),
    ("3 days ago", date(2026, 11, 18)),
]

UNCERTAIN = [
    "kal",  # yesterday or tomorrow
    "parso",
    "pichhle mahine",
    "पिछले महीने",
    "Diwali ke baad",
    "do mahine pehle",
    "do hafte pehle",
    "2 saal se",
    "15 March",  # no year
    "March 2025",  # no day
    "kuch din pehle",
    "ek do din pehle",
    "lagbhag 10 din pehle",
    "10 din baad",
    "25 din",
    "25 din se pehle",
    "15 march 2025 ke baad",
    "31/02/2026",
    "29 feb 2025",
    "22/11/2026",  # one day after the reference date
    "15/03/0025",
    "03/15/2025",  # month first is not accepted
    "15-03/2025",
    "999999999 din pehle",
    "99999999999 din pehle",
]


@pytest.mark.parametrize(("phrase", "expected"), FULL_DATES + RELATIVE)
def test_exact_date_is_provided(phrase: str, expected: date) -> None:
    result = parse_date(phrase, REFERENCE)
    assert result.status is FieldStatus.PROVIDED
    assert result.value == expected


@pytest.mark.parametrize("phrase", UNCERTAIN)
def test_unclear_date_is_uncertain_without_a_value(phrase: str) -> None:
    result = parse_date(phrase, REFERENCE)
    assert result.status is FieldStatus.UNCERTAIN
    assert result.value is None


@pytest.mark.parametrize("phrase", ["", "   ", "।"])
def test_empty_phrase_is_missing(phrase: str) -> None:
    assert parse_date(phrase, REFERENCE).status is FieldStatus.MISSING


def test_relative_date_follows_the_reference_date() -> None:
    assert parse_date("25 din se", date(2027, 1, 2)).value == date(2026, 12, 8)


def test_day_count_crosses_a_leap_day() -> None:
    assert parse_date("2 din pehle", date(2024, 3, 1)).value == date(2024, 2, 28)


@given(st.text())
def test_any_text_never_gives_a_future_date(text: str) -> None:
    result = parse_date(text, REFERENCE)
    assert result.value is None or result.value <= REFERENCE


@given(st.integers(min_value=0, max_value=5000))
def test_day_count_subtracts_exactly(count: int) -> None:
    assert parse_date(f"{count} din pehle", REFERENCE).value == REFERENCE - timedelta(days=count)


@given(st.dates(min_value=date(1900, 1, 1), max_value=REFERENCE))
def test_written_dates_round_trip(day: date) -> None:
    assert parse_date(day.isoformat(), REFERENCE).value == day
    assert parse_date(f"{day.day}/{day.month}/{day.year}", REFERENCE).value == day
