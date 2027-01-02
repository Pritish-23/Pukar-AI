"""Hindi and Hinglish number phrases to integers (build plan, Step 3.1).

Handles digits (ASCII or Devanagari, with commas), Hindi number words in
Devanagari or Roman script, common English number words, the multipliers
sau / hazaar / lakh / crore, and the fraction words aadha, sava, dedh, dhai,
sadhe and paune.

The input must be the number phrase alone. Currency words and sentence text are
the job of ``normalize.money``. Anything unclear returns ``None`` so that the
pipeline can ask the user again; this module never guesses.

Arithmetic uses ``Decimal`` only. No legal rules live here.
"""

import re
import unicodedata
from decimal import Decimal
from typing import Final

_DEVANAGARI_DIGITS: Final = str.maketrans("०१२३४५६७८९", "0123456789")
_NUKTA: Final = "\u093c"
_CHANDRABINDU: Final = "\u0901"
_ANUSVARA: Final = "\u0902"


def _fold(text: str) -> str:
    """Make spelling variants compare equal (case, nukta, chandrabindu)."""
    decomposed = unicodedata.normalize("NFD", text.lower())
    decomposed = decomposed.replace(_NUKTA, "").replace(_CHANDRABINDU, _ANUSVARA)
    return unicodedata.normalize("NFC", decomposed)


def to_ascii_digits(text: str) -> str:
    """Replace Devanagari digits with ASCII digits; leave everything else alone."""
    return text.translate(_DEVANAGARI_DIGITS)


# Hindi 0-99. Every number has its own word, so the table is written out in full.
# Position in the tuple is the value; "|" separates accepted spellings.
# "sath" and "sat" are left out on purpose: they could mean 7 or 60.
_HINDI: Final[tuple[str, ...]] = (
    # 0-9
    "shunya|zero|शून्य|जीरो", "ek|एक", "do|दो", "teen|tin|तीन", "char|chaar|चार",
    "paanch|panch|पांच", "chhe|chhah|chah|che|छह|छः|छे", "saat|सात", "aath|आठ", "nau|नौ",
    # 10-19
    "das|dus|दस", "gyarah|gyara|ग्यारह", "barah|bara|baarah|बारह", "terah|tera|तेरह",
    "chaudah|chauda|चौदह", "pandrah|pandra|पंद्रह|पन्द्रह", "solah|sola|सोलह",
    "satrah|satra|सत्रह", "atharah|athara|अठारह", "unnis|unees|उन्नीस",
    # 20-29
    "bees|bis|बीस", "ikkis|ikis|इक्कीस", "bais|baees|baais|बाईस", "teis|teyis|तेईस",
    "chaubis|chobis|चौबीस", "pachis|pacchis|pachees|पच्चीस", "chhabbis|chabbis|छब्बीस",
    "sattais|सत्ताईस", "atthais|athais|अट्ठाईस", "untees|untis|उनतीस",
    # 30-39
    "tees|तीस", "ikattis|ikatis|इकतीस", "battis|batis|बत्तीस", "taintis|tentis|तैंतीस",
    "chauntis|chautis|चौंतीस", "paintis|pentis|पैंतीस", "chhattis|chattis|छत्तीस",
    "saintis|sentis|सैंतीस", "adtis|artis|अड़तीस", "untalis|untaalis|उनतालीस",
    # 40-49
    "chalis|chaalis|challis|चालीस", "iktalis|iktaalis|इकतालीस", "bayalis|byalis|बयालीस",
    "taintalis|tetalis|तैंतालीस", "chauvalis|chavalis|chawalis|चवालीस|चौवालीस",
    "paintalis|pentalis|पैंतालीस", "chhiyalis|chiyalis|छियालीस", "saintalis|sentalis|सैंतालीस",
    "adtalis|artalis|अड़तालीस", "unchas|unchaas|उनचास",
    # 50-59
    "pachas|pachaas|पचास", "ikyavan|ikyawan|इक्यावन", "bavan|bawan|बावन",
    "tirpan|trepan|तिरेपन|तिरपन", "chauvan|chauwan|चौवन", "pachpan|पचपन", "chhappan|chappan|छप्पन",
    "sattavan|sattawan|सत्तावन", "atthavan|athavan|athawan|अट्ठावन", "unsath|उनसठ",
    # 60-69
    "saath|साठ", "iksath|इकसठ", "basath|बासठ", "tirsath|तिरसठ", "chausath|chaunsath|चौंसठ",
    "painsath|पैंसठ", "chhiyasath|chiyasath|छियासठ", "sadsath|sarsath|सड़सठ",
    "adsath|arsath|अड़सठ", "unhattar|उनहत्तर",
    # 70-79
    "sattar|सत्तर", "ikhattar|इकहत्तर", "bahattar|बहत्तर", "tihattar|तिहत्तर",
    "chauhattar|चौहत्तर", "pachhattar|pachattar|pichattar|पचहत्तर", "chhihattar|chihattar|छिहत्तर",
    "satattar|सतहत्तर", "athhattar|athattar|अठहत्तर", "unasi|unnasi|उन्यासी|उनासी",
    # 80-89
    "assi|अस्सी", "ikyasi|इक्यासी", "bayasi|बयासी", "tirasi|तिरासी", "chaurasi|चौरासी",
    "pachasi|पचासी", "chhiyasi|chiyasi|छियासी", "sattasi|satasi|सत्तासी",
    "atthasi|athasi|अट्ठासी", "navasi|नवासी",
    # 90-99
    "nabbe|नब्बे", "ikyanve|ikyanwe|इक्यानवे", "banve|banwe|बानवे", "tiranve|tiranwe|तिरानवे",
    "chauranve|chauranwe|चौरानवे", "pachanve|pachanwe|पचानवे", "chhiyanve|chiyanve|छियानवे",
    "sattanve|sattanwe|सत्तानवे", "atthanve|athanve|अट्ठानवे", "ninyanve|ninyanwe|निन्यानवे",
)  # fmt: skip

_ENGLISH_UNITS: Final = (
    "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen",
    "eighteen", "nineteen",
)  # fmt: skip
_ENGLISH_TENS: Final = (
    "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety",
)  # fmt: skip


def _build_number_words() -> dict[str, int]:
    words: dict[str, int] = {}
    entries = [(spelling, value) for value, row in enumerate(_HINDI) for spelling in row.split("|")]
    entries += [(word, value) for value, word in enumerate(_ENGLISH_UNITS, start=1)]
    entries += [(word, value * 10) for value, word in enumerate(_ENGLISH_TENS, start=2)]
    for spelling, value in entries:
        # A spelling listed under two values is a bug in the table: fail at import.
        if words.setdefault(_fold(spelling), value) != value:
            raise ValueError(f"number word {spelling!r} has two values")
    return words


def _folded(spellings: str) -> frozenset[str]:
    return frozenset(_fold(s) for s in spellings.split("|"))


_NUMBER_WORDS: Final = _build_number_words()

_HUNDRED: Final = 100
_THOUSAND: Final = 1_000
_LAKH: Final = 100_000
_CRORE: Final = 10_000_000

_MULTIPLIERS: Final[dict[str, int]] = {
    word: size
    for size, spellings in (
        (_HUNDRED, "sau|सौ|hundred"),
        (_THOUSAND, "hazaar|hazar|hajar|hajaar|हज़ार|thousand|k"),
        (_LAKH, "lakh|lakhs|lac|lacs|लाख"),
        (_CRORE, "crore|crores|karod|karor|cr|करोड़"),
    )
    for word in _folded(spellings)
}

_HALF: Final = _folded("aadha|adha|आधा")
_DEDH: Final = _folded("dedh|derh|डेढ़")
_DHAI: Final = _folded("dhai|dhaai|adhai|ढाई|अढ़ाई")

# Words that change the number after them: (offset, smallest number allowed,
# value when a multiplier follows directly). "sava lakh" is 1.25 lakh and
# "sava do lakh" is 2.25 lakh. 1.5 and 2.5 are "dedh" and "dhai", so "sadhe"
# starts at three.
_MODIFIERS: Final[dict[str, tuple[Decimal, int, Decimal | None]]] = {
    **{w: (Decimal("0.25"), 2, Decimal("1.25")) for w in _folded("sava|sawa|सवा")},
    **{w: (Decimal("0.5"), 3, None) for w in _folded("sadhe|saadhe|sade|saade|साढ़े")},
    **{w: (Decimal("-0.25"), 2, Decimal("0.75")) for w in _folded("paune|pone|पौने")},
}

_JOINERS: Final = _folded("aur|और|and")

# Plain digits, or Western (1,500,000) or Indian (15,00,000) comma grouping.
_DIGITS: Final = re.compile(
    r"(?:\d+|\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})*,\d{3})(?:\.\d+)?", re.ASCII
)
_GLUED: Final = re.compile(r"([\d.,]*\d)([^\d.,]+)")


def _tokenize(text: str) -> list[str]:
    folded = to_ascii_digits(_fold(text))
    folded = re.sub(r"(?<=[^\d\s])-(?=[^\d\s])", " ", folded)  # "twenty-five"
    tokens: list[str] = []
    for raw in folded.split():
        glued = _GLUED.fullmatch(raw)  # "42k", "5hazaar"
        tokens.extend(glued.groups() if glued else (raw,))
    return tokens


def _atoms(tokens: list[str]) -> list[tuple[str, Decimal]] | None:
    """Classify tokens as (kind, value) pairs; None if any token is not understood.

    Kinds: "num", "tens" (English twenty..ninety), "mult", "join".
    """
    atoms: list[tuple[str, Decimal]] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        following = tokens[index + 1] if index + 1 < len(tokens) else None
        if token in _MODIFIERS:
            offset, minimum, alone = _MODIFIERS[token]
            number = _NUMBER_WORDS.get(following or "")
            if number is None and following is not None and _DIGITS.fullmatch(following):
                number = int(following) if following.isdigit() else None
            if number is not None and number >= minimum:
                atoms.append(("num", Decimal(number) + offset))
                index += 1  # the number has been consumed too
            elif alone is not None and following in _MULTIPLIERS:
                atoms.append(("num", alone))
            else:
                return None
        elif token in _MULTIPLIERS:
            atoms.append(("mult", Decimal(_MULTIPLIERS[token])))
        elif token in _NUMBER_WORDS:
            kind = "tens" if token in _ENGLISH_TENS else "num"
            atoms.append((kind, Decimal(_NUMBER_WORDS[token])))
        elif token in _HALF:
            atoms.append(("num", Decimal("0.5")))
        elif token in _DEDH:
            atoms.append(("num", Decimal("1.5")))
        elif token in _DHAI:
            atoms.append(("num", Decimal("2.5")))
        elif token in _JOINERS:
            atoms.append(("join", Decimal(0)))
        elif _DIGITS.fullmatch(token):
            atoms.append(("num", Decimal(token.replace(",", ""))))
        else:
            return None
        index += 1
    return atoms


def _combine(atoms: list[tuple[str, Decimal]]) -> Decimal | None:
    """Add up atoms in Indian place-value order; None if the order makes no sense."""
    total = Decimal(0)
    hundreds: Decimal | None = None  # the "X sau" part of the group being built
    unit: Decimal | None = None  # the part below one hundred (or a digit string)
    last: Decimal | None = None  # last multiplier of a thousand or more
    previous = ""
    for kind, value in atoms:
        if kind == "join":
            if previous != "mult":
                return None
        elif kind in ("num", "tens"):
            if previous == "tens" and unit is not None and kind == "num" and 1 <= value <= 9:
                unit += value  # "forty two"
            elif unit is not None or (hundreds is not None and value >= _HUNDRED):
                return None  # two numbers in a row, e.g. "do chaar hazaar"
            else:
                unit = value
        elif value == _HUNDRED:
            coefficient = Decimal(1) if unit is None else unit
            if hundreds is not None or not 0 < coefficient < _HUNDRED:
                return None
            hundreds, unit = coefficient * value, None
        else:
            empty = hundreds is None and unit is None
            if empty and total:
                return None
            coefficient = Decimal(1) if empty else (hundreds or Decimal(0)) + (unit or Decimal(0))
            if coefficient <= 0 or (coefficient >= _THOUSAND and value < _CRORE):
                return None
            if last is not None and (value >= last or coefficient * value >= last):
                return None  # multipliers must go from large to small
            total += coefficient * value
            hundreds, unit, last = None, None, value
        previous = kind

    if previous == "join":
        return None
    rest = (hundreds or Decimal(0)) + (unit or Decimal(0))
    if last is not None and rest >= last:
        return None
    # "do lakh pachas" is often meant as 2,50,000 but reads as 2,00,050: ask.
    bare_rest = hundreds is None and unit is not None and unit < _HUNDRED
    if last is not None and last >= _LAKH and bare_rest:
        return None
    return total + rest


def parse_number(text: str) -> int | None:
    """Convert a number phrase to a whole number.

    Returns None when the phrase is empty, contains an unknown word, is
    ambiguous, or does not come to a whole number ("dedh" alone).
    """
    atoms = _atoms(_tokenize(text))
    if not atoms:
        return None
    value = _combine(atoms)
    if value is None or value != value.to_integral_value():
        return None
    return int(value)
