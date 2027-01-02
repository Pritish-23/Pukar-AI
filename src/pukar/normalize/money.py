"""Spoken or written rupee amounts to ``Decimal`` (build plan, Step 3.2).

The input is one amount phrase, such as "Rs. 42,000/-" or "bayalis hazaar ka".
Currency words and a few filler words are removed from both ends, then digits
are read directly and number words are read by ``normalize.numbers_hi``.

Anything else returns ``None`` so that the pipeline can ask the user again. That
includes rough amounts ("lagbhag 40 hazaar"), ranges and foreign currencies.

Money is never a float. No legal rules live here.
"""

import re
from decimal import Decimal
from typing import Final

from pukar.normalize.numbers_hi import parse_number, to_ascii_digits


def _words(spellings: str) -> frozenset[str]:
    return frozenset(spellings.split("|"))


_CURRENCY: Final = _words(
    "₹|rs|inr|rupee|rupees|rupay|rupaye|rupaya|rupiya|rupiye|rupya|rupye|"
    "रु|रुपये|रुपए|रुपया|रुपयों|रूपये|रूपए|रूपया"
)
# Words that carry no meaning for the value when they sit at the edge of a phrase.
_LEADING_FILLERS: Final = _words("sirf|only|सिर्फ")
_TRAILING_FILLERS: Final = _words("ka|ki|ke|ko|me|mein|only|का|की|के|को|में")

# "42,000/-" is a common way of writing "42,000 only".
_SLASH_DASH: Final = re.compile(r"(?<=\d)\s*/[-=]")
# Separate a currency mark written against the number: "Rs.42000", "42000rs".
_MARK_BEFORE: Final = re.compile(r"(₹|\brs\.?|\binr|रु\.?)(?=\s*\d)")
_MARK_AFTER: Final = re.compile(r"(?<=\d)(?=₹|rs\b|rup|inr\b|रु|रू)")

# A number written in digits, with at most two decimal places (paise).
_AMOUNT: Final = re.compile(
    r"(?:\d+|\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})*,\d{3})(?:\.\d{1,2})?", re.ASCII
)


def _tokenize(text: str) -> list[str]:
    prepared = to_ascii_digits(text.lower())
    prepared = _SLASH_DASH.sub(" ", prepared)
    prepared = _MARK_BEFORE.sub(r" \1 ", prepared)
    prepared = _MARK_AFTER.sub(" ", prepared)
    stripped = (token.rstrip(".,!?।") for token in prepared.split())
    return [token for token in stripped if token]


def _trim(tokens: list[str]) -> list[str]:
    """Drop currency words and fillers from both ends, never from the middle."""
    start, end = 0, len(tokens)
    while start < end and tokens[start] in _CURRENCY | _LEADING_FILLERS:
        start += 1
    while end > start and tokens[end - 1] in _CURRENCY | _TRAILING_FILLERS:
        end -= 1
    return tokens[start:end]


def parse_amount(text: str) -> Decimal | None:
    """Convert an amount phrase to rupees, or None if it is not clearly one amount."""
    tokens = _trim(_tokenize(text))
    if len(tokens) == 1 and _AMOUNT.fullmatch(tokens[0]):
        return Decimal(tokens[0].replace(",", ""))
    number = parse_number(" ".join(tokens))
    return None if number is None else Decimal(number)
