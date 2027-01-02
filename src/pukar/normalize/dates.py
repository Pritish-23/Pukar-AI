"""Absolute and relative dates in Hindi, Hinglish and English (build plan, Step 3.3).

Only dates that pin down one day are accepted:
  * full dates: "2026-03-15", "15/03/2026" (day first), "15 March 2026";
  * "aaj" and "yesterday";
  * day counts: "25 din se", "10 din pehle", "3 days ago".

Everything else that was said is returned as UNCERTAIN with no value, so that the
dialogue manager asks a follow-up question. That covers dates without a year,
counts in weeks, months or years (people round them), "pichhle mahine",
"Diwali ke baad", bare "kal", impossible dates and dates in the future.

The reference date is always passed in; this module never reads the clock.
No legal rules live here.
"""

import re
import unicodedata
from datetime import date, timedelta
from typing import Final

from pukar.normalize.numbers_hi import parse_number, to_ascii_digits
from pukar.schema.case import TDate

_NUKTA: Final = "\u093c"
# Guards against misheard or mistyped years such as "0025".
_EARLIEST_YEAR: Final = 1900
_CENTURY: Final = 2000  # "15/03/26" is read as 2026


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.lower()).replace(_NUKTA, "")
    return unicodedata.normalize("NFC", decomposed)


def _words(spellings: str) -> frozenset[str]:
    return frozenset(_fold(spellings).split("|"))


# One row per month, January first.
_MONTH_SPELLINGS: Final = (
    "january|jan|janvari|जनवरी",
    "february|feb|farvari|farwari|फरवरी",
    "march|mar|maarch|मार्च",
    "april|apr|aprail|अप्रैल",
    "may|मई",
    "june|jun|joon|जून",
    "july|jul|julai|जुलाई",
    "august|aug|agast|अगस्त",
    "september|sep|sept|sitambar|सितंबर|सितम्बर",
    "october|oct|aktubar|अक्टूबर|अक्तूबर",
    "november|nov|navambar|नवंबर|नवम्बर",
    "december|dec|disambar|दिसंबर|दिसम्बर",
)
_MONTHS: Final = {
    name: number for number, row in enumerate(_MONTH_SPELLINGS, start=1) for name in _words(row)
}

_TODAY: Final = _words("aaj|today|आज")
_YESTERDAY: Final = _words("yesterday|beete kal|bite kal|बीते कल")

_LEADING_FILLERS: Final = _words("on|dated|dinank|दिनांक")
_TRAILING_FILLERS: Final = _words("ko|ka|ki|ke|se|me|mein|को|का|की|के|से|में")
_DATE_WORDS: Final = _words("tareekh|tarikh|तारीख")

# "25 din se", "pichhle 25 din se", "aaj se 10 din pehle", "3 days ago".
_DAYS_AGO: Final = re.compile(
    r"(?:(?:aaj se|आज से|pichhle|pichle|पिछले) )?"
    r"(?P<count>.+?) (?:din|dino|dinon|day|days|दिन|दिनों) "
    r"(?:se|pehle|pahle|pahele|ago|से|पहले)"
)
_ISO: Final = re.compile(r"(?P<year>\d{4})-(?P<month>\d{1,2})-(?P<day>\d{1,2})", re.ASCII)
_DAY_FIRST: Final = re.compile(
    r"(?P<day>\d{1,2})([/.-])(?P<month>\d{1,2})\2(?P<year>\d{4}|\d{2})", re.ASCII
)
_ORDINAL: Final = re.compile(r"(?<=\d)(?:st|nd|rd|th)\b")


def _tokenize(text: str) -> list[str]:
    prepared = to_ascii_digits(_fold(text)).replace(",", " ")
    prepared = _ORDINAL.sub("", prepared)
    stripped = (token.rstrip(".!?।") for token in prepared.split())
    return [token for token in stripped if token]


def _build(year: int, month: int, day: int) -> date | None:
    if year < _EARLIEST_YEAR:
        return None
    try:
        return date(year, month, day)
    except ValueError:  # for example 31 February
        return None


def _absolute(tokens: list[str]) -> date | None:
    """Read a full date (day, month and year); None for anything less."""
    start, end = 0, len(tokens)
    while start < end and tokens[start] in _LEADING_FILLERS:
        start += 1
    while end > start and tokens[end - 1] in _TRAILING_FILLERS:
        end -= 1
    parts = [token for token in tokens[start:end] if token not in _DATE_WORDS]

    if len(parts) == 1:
        match = _ISO.fullmatch(parts[0]) or _DAY_FIRST.fullmatch(parts[0])
        if match is None:
            return None
        year = int(match["year"])
        if len(match["year"]) == 2:
            year += _CENTURY
        return _build(year, int(match["month"]), int(match["day"]))

    if len(parts) != 3:
        return None
    first, second, year_text = parts
    if first in _MONTHS:  # "March 15 2026"
        first, second = second, first
    if second not in _MONTHS or not re.fullmatch(r"[0-9]{1,2}", first):
        return None
    if not re.fullmatch(r"[0-9]{4}", year_text):
        return None
    return _build(int(year_text), _MONTHS[second], int(first))


def _relative(phrase: str, reference_date: date) -> date | None:
    if phrase in _TODAY:
        return reference_date
    if phrase in _YESTERDAY:
        return reference_date - timedelta(days=1)
    match = _DAYS_AGO.fullmatch(phrase)
    if match is None:
        return None
    count = parse_number(match["count"])
    if count is None:
        return None
    try:
        return reference_date - timedelta(days=count)
    except OverflowError:  # an absurdly large count
        return None


def parse_date(text: str, reference_date: date) -> TDate:
    """Convert a date phrase to a tracked date.

    Returns MISSING for empty text, PROVIDED when exactly one day is meant, and
    UNCERTAIN (without a value) for everything else.
    """
    tokens = _tokenize(text)
    if not tokens:
        return TDate()
    value = _relative(" ".join(tokens), reference_date) or _absolute(tokens)
    if value is None or value.year < _EARLIEST_YEAR or value > reference_date:
        return TDate.uncertain()
    return TDate.of(value)
