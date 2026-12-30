"""Find legal citations in a draft and check each one against the verified Act.

A draft notice may only cite provisions that exist in the verified corpus (the
closed world) and, when a retrieved set is supplied, only provisions that were
actually retrieved or otherwise allowed. This module:

1. extracts citations from English, Hindi (Devanagari) and Hinglish text, such as
   "Section 34(2)(a)", "sections 35 and 36", "धारा ३९(१)", "sub-section (2) of
   section 69", and notes which statute each one names;
2. verifies every citation against the corpus and returns a structured result:
   ``valid``, ``unknown_section``, ``wrong_subsection``, ``not_in_retrieved_set``,
   ``heading_mismatch`` or ``other_statute``;
3. optionally asks a ``SupportChecker`` whether the sentence around a citation is
   plausibly about the cited provision.

What this module cannot do: it cannot tell that a real, existing section was
cited for the wrong *legal proposition*. Number checks only prove the provision
exists. The support check is a heuristic that flags suspicious pairs for human
review; it does not prove a claim is legally right. Citations it fails to
extract (for example an unusual wording) are not checked at all, so callers must
also keep legal text in templates and let a model only fill in facts.

Nothing here touches the network, a model or the clock.
"""

import re
from collections.abc import Collection
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from enum import StrEnum
from typing import Final, Protocol

from pukar.legal_rag.models import LegalCorpus, Section

CLAIM_WINDOW: Final = 160
STATUTE_LOOKAHEAD: Final = 140
STATUTE_LOOKBEHIND: Final = 110
HEADING_SIMILARITY: Final = 0.8
MAX_RANGE: Final = 40

_DEVANAGARI_DIGITS: Final = str.maketrans("०१२३४५६७८९", "0123456789")
_NO_LETTER_BEFORE = r"(?<![A-Za-z\u0900-\u097F])"
_NO_LETTER_AFTER = r"(?![A-Za-z\u0900-\u097F])"
_HEAD = re.compile(
    _NO_LETTER_BEFORE
    + r"(?:sections?|secs?\.?|s\.|u/s|धाराओं|धारा|सेक्शन|dhaara|dhara)"
    + _NO_LETTER_AFTER,
    re.IGNORECASE,
)
_UNIT = (
    r"(?!\s*(?:days?|months?|years?|weeks?|hours?|rupees?|rs\b|lakhs?|crores?|per\s*cent|%"
    r"|दिन|महीने|महीना|साल|वर्ष|रुपये|लाख|करोड़))"
)
_PAREN = r"\(\s*([0-9]{1,3}[A-Za-z]?|[A-Za-z]{1,3})\s*\)"
# A section number with any attached letter ("43A", "69-A", "69क"). Dropping the letter
# would read an invented Section 69A as the real Section 69.
_NUMBER = r"\d{1,4}(?:(?:-?[A-Z]{1,2}|[a-z]|[क-घ])(?![A-Za-z\u0900-\u097F]))?"
_ITEM = re.compile(rf"\s*({_NUMBER})(?!\d){_UNIT}((?:\s*{_PAREN})*)")
_PAREN_TOKEN = re.compile(_PAREN)
_CLAUSE_CONTINUATION = re.compile(r"\s*(?:,|and|or|और|तथा|या)\s*\(\s*([A-Za-z]{1,3})\s*\)", re.I)
_POST_SUBSECTION = re.compile(
    r"\s*,?\s*(?:(?:की|के)\s+)?(?:sub-?\s?sections?|उप-?धारा)\s*\(\s*(\d{1,3}[A-Za-z]?)\s*\)",
    re.IGNORECASE,
)
_POST_CLAUSE = re.compile(r"\s*,?\s*(?:clause|खंड|खण्ड)\s*\(\s*([A-Za-z]{1,3})\s*\)", re.I)
_SEPARATOR = re.compile(r"\s*(?:,\s*(?:and|or)\s+|,|\band\b|\bor\b|&|तथा|और|\bव\b|या)\s*", re.I)
_RANGE = re.compile(rf"\s*(?:(?i:to)|-|–|—|से)\s*({_NUMBER})(?!\d)")
_PRE_PARTS = re.compile(
    r"(?:(?:clause|खंड|खण्ड)\s*\(\s*([A-Za-z]{1,3})\s*\)\s*(?:of|के|की)?\s*)?"
    r"(?:(?:sub-?\s?section|उप-?धारा)\s*\(\s*(\d{1,3}[A-Za-z]?)\s*\)\s*(?:of|के|की)?\s*(?:the\s+)?)$",
    re.IGNORECASE,
)
_STATUTE_NAME = (
    r"(?P<name>(?:(?:[A-Z][\w&'’.-]*|of|and|for)\s+){0,8}?"
    r"(?:Act|Code|Constitution|CPA)(?:\s*,?\s*(?:of\s+)?\d{4})?)"
)
_STATUTE_AFTER = re.compile(
    r"^\s*,?\s*(?i:of|under|in)\s+(?i:the\s+|this\s+|said\s+)?" + _STATUTE_NAME
)
_STATUTE_BEFORE = re.compile(
    r"(?:(?i:under|in|as\s+per|per|of)\s+(?i:the\s+)?)?" + _STATUTE_NAME + r"\s*,?\s*[(\[]?\s*$"
)
_STATUTE_BEFORE_HINDI = re.compile(
    r"(?P<name>[\u0900-\u097F\s]{3,80}?(?:अधिनियम|संहिता|संविधान))\s*,?\s*(?P<year>\d{4})?\s*"
    r"(?:की|के|का|में)?\s*$"
)
_HEADING_PAREN = re.compile(r"^\s*[(\[]\s*(?P<h>[A-Za-z][^()\[\]\n\d]{3,80}?)\s*[)\]]")
_HEADING_TITLED = re.compile(
    r"^\s*,?\s*(?i:titled|headed|entitled|captioned|called)\s*[“\"'‘](?P<h>[^”\"'’\n]{3,80})[”\"'’]"
)
_MONEY = re.compile(r"₹|\brs\b\.?|rupees|crore|lakh|रुपये|रुपए|लाख|करोड़", re.IGNORECASE)
_THIS_ACT_WORDS: Final = {"act", "the act", "this act", "said act", "the said act"}
_CPA_NAME_HINTS: Final = ("consumer protection act", "उपभोक्ता संरक्षण अधिनियम", "cpa")
HINDI_NAME_WORDS: Final = 5
_CPA_YEAR: Final = "2019"
_CHUNK_ID = re.compile(r"^s(\d+)(?:\.(.+))?$")


class CitationStatus(StrEnum):
    """Outcome of checking one citation."""

    VALID = "valid"
    UNKNOWN_SECTION = "unknown_section"
    WRONG_SUBSECTION = "wrong_subsection"
    NOT_IN_RETRIEVED_SET = "not_in_retrieved_set"
    HEADING_MISMATCH = "heading_mismatch"
    OTHER_STATUTE = "other_statute"


@dataclass(frozen=True)
class Citation:
    """One cited provision found in a draft."""

    raw: str
    start: int
    end: int
    section: str
    subsection: str | None
    clauses: tuple[str, ...]
    statute_name: str | None
    statute_is_cpa2019: bool
    statute_stated: bool
    stated_heading: str | None
    claim: str

    @property
    def label(self) -> str:
        """The provision in tidy form, e.g. 'Section 34(2)(a)'."""
        parts = f"Section {self.section}"
        if self.subsection:
            parts += f"({self.subsection})"
        return parts + "".join(f"({clause})" for clause in self.clauses)


@dataclass(frozen=True)
class SupportVerdict:
    """A support checker's opinion on whether a claim fits a cited provision."""

    supported: bool
    score: float
    method: str


class SupportChecker(Protocol):
    """Heuristic check that the text around a citation is about the cited provision."""

    def check(self, claim: str, citation: Citation) -> SupportVerdict:
        """Return whether ``claim`` plausibly concerns the provision ``citation`` names."""
        ...


@dataclass(frozen=True)
class CitationCheck:
    """The result for one citation."""

    citation: Citation
    status: CitationStatus
    detail: str
    actual_heading: str | None = None
    warnings: tuple[str, ...] = ()
    support: SupportVerdict | None = None

    @property
    def is_valid(self) -> bool:
        """True only for ``valid``; a failed support check is reported separately."""
        return self.status is CitationStatus.VALID


@dataclass(frozen=True)
class VerificationReport:
    """Every citation found in a draft, with its result."""

    checks: tuple[CitationCheck, ...]
    retrieved_set_checked: bool = field(default=False)

    @property
    def invalid(self) -> tuple[CitationCheck, ...]:
        """Citations that failed a structural check."""
        return tuple(check for check in self.checks if not check.is_valid)

    @property
    def unsupported(self) -> tuple[CitationCheck, ...]:
        """Structurally valid citations whose claim looks unrelated to the provision."""
        return tuple(
            check
            for check in self.checks
            if check.is_valid and check.support is not None and not check.support.supported
        )

    @property
    def all_valid(self) -> bool:
        """True when nothing failed and no claim looks unsupported."""
        return not self.invalid and not self.unsupported


# ------------------------------------------------------------ extraction


def normalise_text(text: str) -> str:
    """Convert Devanagari digits to ASCII so "३४" and "34" read the same."""
    return text.translate(_DEVANAGARI_DIGITS)


def _tidy(text: str) -> str:
    return " ".join(text.split())


def _parse_parens(block: str) -> tuple[str | None, tuple[str, ...]]:
    """Split "(2)(a)(ii)" into sub-section "2" and clauses ("a", "ii")."""
    tokens = _PAREN_TOKEN.findall(block)
    subsection: str | None = None
    if tokens and tokens[0][0].isdigit():
        subsection = tokens.pop(0)
    return subsection, tuple(tokens)


def _statute_from_name(name: str, year: str | None) -> tuple[str, bool]:
    """Return (display name, is it the Consumer Protection Act, 2019)."""
    tidy = _tidy(name).strip(" ,.")
    lowered = tidy.lower()
    if lowered in _THIS_ACT_WORDS:
        return tidy, True
    has_cpa = any(hint in lowered for hint in _CPA_NAME_HINTS)
    years = re.findall(r"\d{4}", lowered) + ([year] if year else [])
    if has_cpa and (_CPA_YEAR in years or not years):
        return tidy, True
    return tidy, False


def _statute_after(text: str, position: int) -> tuple[str | None, bool, int]:
    window = text[position : position + STATUTE_LOOKAHEAD]
    match = _STATUTE_AFTER.match(window)
    if not match:
        return None, False, position
    name, is_cpa = _statute_from_name(match.group("name"), None)
    return name, is_cpa, position + match.end()


def _statute_before(text: str, position: int) -> tuple[str | None, bool]:
    window = text[max(0, position - STATUTE_LOOKBEHIND) : position]
    english = _STATUTE_BEFORE.search(window)
    if english:
        name, is_cpa = _statute_from_name(english.group("name"), None)
        return name, is_cpa
    hindi = _STATUTE_BEFORE_HINDI.search(window)
    if hindi:
        words = hindi.group("name").split()[-HINDI_NAME_WORDS:]
        name, is_cpa = _statute_from_name(" ".join(words), hindi.group("year"))
        return name, is_cpa
    return None, False


def _stated_heading(text: str, position: int) -> tuple[str | None, int]:
    window = text[position : position + 120]
    for pattern in (_HEADING_PAREN, _HEADING_TITLED):
        match = pattern.match(window)
        if match:
            return _tidy(match.group("h")), position + match.end()
    return None, position


@dataclass
class _Item:
    section: str
    subsection: str | None
    clauses: list[str]


def _read_items(text: str, head_end: int) -> tuple[list[_Item], int]:
    """Read "34(2)(a), 35 and 36" after a head word; returns the items and end position."""
    items: list[_Item] = []
    position = head_end
    while True:
        match = _ITEM.match(text, position)
        if not match:
            break
        subsection, clauses = _parse_parens(match.group(2) or "")
        position = match.end()
        range_end = None if match.group(2) else _RANGE.match(text, position)
        first = _Item(match.group(1), subsection, list(clauses))
        if range_end is None:
            items.append(first)
        else:
            low, high = match.group(1), range_end.group(1)
            if low.isdigit() and high.isdigit() and int(low) < int(high) <= int(low) + MAX_RANGE:
                items.extend(_Item(str(n), None, []) for n in range(int(low), int(high) + 1))
                position = range_end.end()
            else:
                items.append(first)
                # A lettered end ("35 to 37A") cannot be expanded; check it on its own.
                if not (low.isdigit() and high.isdigit()):
                    items.append(_Item(high, None, []))
                    position = range_end.end()
        extra = _read_clause_details(text, position, items[-1])
        position = extra
        separator = _SEPARATOR.match(text, position)
        if not separator:
            break
        following = _ITEM.match(text, separator.end())
        if not following:
            break
        position = separator.end()
    return items, position


def _read_clause_details(text: str, position: int, item: _Item) -> int:
    """Absorb "and (b)", ", sub-section (2)" and ", clause (a)" after an item."""
    while True:
        continuation = _CLAUSE_CONTINUATION.match(text, position)
        if continuation and (item.subsection or item.clauses):
            item.clauses.append(continuation.group(1))
            position = continuation.end()
            continue
        sub = _POST_SUBSECTION.match(text, position)
        if sub and item.subsection is None:
            item.subsection = sub.group(1)
            position = sub.end()
            continue
        clause = _POST_CLAUSE.match(text, position)
        if clause:
            item.clauses.append(clause.group(1))
            position = clause.end()
            continue
        return position


def extract_citations(text: str) -> list[Citation]:
    """Find every section citation in ``text`` (English, Hindi or Hinglish)."""
    text = normalise_text(text)
    found: list[Citation] = []
    cursor = 0
    for head in _HEAD.finditer(text):
        if head.start() < cursor:
            continue
        items, end = _read_items(text, head.end())
        if not items:
            continue
        cursor = end
        heading, heading_end = _stated_heading(text, end)
        name, is_cpa, statute_end = _statute_after(text, heading_end)
        if name is None:
            name, is_cpa = _statute_before(text, head.start())
        elif heading is None:
            heading, statute_end = _stated_heading(text, statute_end)
        stated = name is not None
        if name is None:
            is_cpa = True  # no statute named: the draft is about the Act, so assume it
        pre = _PRE_PARTS.search(text[max(0, head.start() - 90) : head.start()])
        span_end = max(end, heading_end, statute_end)
        raw = text[head.start() : span_end]
        claim = _tidy(text[max(0, head.start() - CLAIM_WINDOW) : span_end + CLAIM_WINDOW])
        for index, item in enumerate(items):
            subsection, clauses = item.subsection, tuple(item.clauses)
            if index == 0 and pre and (pre.group(1) or pre.group(2)):
                subsection = subsection or pre.group(2)
                clauses = clauses or ((pre.group(1),) if pre.group(1) else ())
            found.append(
                Citation(
                    raw=_tidy(raw),
                    start=head.start(),
                    end=span_end,
                    section=item.section,
                    subsection=subsection,
                    clauses=clauses,
                    statute_name=name,
                    statute_is_cpa2019=is_cpa,
                    statute_stated=stated,
                    stated_heading=heading if len(items) == 1 else None,
                    claim=claim,
                )
            )
        cursor = span_end
    return found


# ------------------------------------------------------------ verification


def _normalise_heading(heading: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", heading.lower()).split())


def headings_match(stated: str, actual: str) -> bool:
    """True if a quoted heading is the section's real one, allowing small wording slips."""
    left, right = _normalise_heading(stated), _normalise_heading(actual)
    if not left or not right:
        return False
    if left in right or right in left:
        return True
    return SequenceMatcher(None, left, right).ratio() >= HEADING_SIMILARITY


def _allowed_pairs(allowed_chunk_ids: Collection[str]) -> set[tuple[str, str]]:
    pairs: set[tuple[str, str]] = set()
    for chunk_id in allowed_chunk_ids:
        match = _CHUNK_ID.match(chunk_id)
        if match:
            pairs.add((match.group(1), match.group(2) or ""))
    return pairs


def _in_allowed_set(citation: Citation, allowed: set[tuple[str, str]]) -> bool:
    for section, label in allowed:
        if section != citation.section:
            continue
        if citation.subsection is None or label == citation.subsection or label == "":
            return True
    return False


def _structure_error(citation: Citation, section: Section) -> str | None:
    """Return why the sub-section or clause does not exist, or None if they do."""
    if citation.subsection is not None:
        part = section.subsection(citation.subsection)
        if part is None:
            have = [p.label for p in section.subsections if p.label]
            listing = ", ".join(f"({label})" for label in have) or "no numbered sub-sections"
            return f"Section {section.number} has {listing}, not ({citation.subsection})"
        known = set(part.clause_labels)
        scope = f"Section {section.number}({citation.subsection})"
    else:
        known = {label for p in section.subsections for label in p.clause_labels}
        scope = f"Section {section.number}"
    for clause in citation.clauses:
        if clause.lower() not in known:
            return f"{scope} has no clause ({clause})"
    return None


def _money_warning(citation: Citation, section: Section) -> tuple[str, ...]:
    if section.superseded_money_note and _MONEY.search(citation.claim):
        return (
            f"Section {section.number} still shows old money limits in the Act text "
            f"({section.superseded_money_note}); do not quote them.",
        )
    return ()


def check_citation(
    citation: Citation,
    corpus: LegalCorpus,
    *,
    allowed: set[tuple[str, str]] | None = None,
    support_checker: SupportChecker | None = None,
) -> CitationCheck:
    """Check one citation; the first failing rule decides the status."""
    if not citation.statute_is_cpa2019:
        name = citation.statute_name or "another statute"
        return CitationCheck(
            citation,
            CitationStatus.OTHER_STATUTE,
            f"cites {name}; only the Consumer Protection Act, 2019 is in the verified corpus",
        )
    section = corpus.section(citation.section)
    if section is None:
        return CitationCheck(
            citation,
            CitationStatus.UNKNOWN_SECTION,
            f"the Consumer Protection Act, 2019 has no Section {citation.section} "
            f"(it has Sections 1 to {len(corpus.sections)})",
        )
    problem = _structure_error(citation, section)
    if problem:
        return CitationCheck(
            citation, CitationStatus.WRONG_SUBSECTION, problem, actual_heading=section.heading
        )
    if citation.stated_heading and not headings_match(citation.stated_heading, section.heading):
        return CitationCheck(
            citation,
            CitationStatus.HEADING_MISMATCH,
            f"the draft calls Section {section.number} '{citation.stated_heading}' "
            f"but its heading is '{section.heading}'",
            actual_heading=section.heading,
        )
    if allowed is not None and not _in_allowed_set(citation, allowed):
        return CitationCheck(
            citation,
            CitationStatus.NOT_IN_RETRIEVED_SET,
            f"{citation.label} exists but was not among the retrieved or allowed provisions",
            actual_heading=section.heading,
        )
    warnings = list(_money_warning(citation, section))
    if not citation.statute_stated:
        warnings.append("no statute named; assumed the Consumer Protection Act, 2019")
    support = support_checker.check(citation.claim, citation) if support_checker else None
    return CitationCheck(
        citation,
        CitationStatus.VALID,
        f"{citation.label} exists: {section.heading}",
        actual_heading=section.heading,
        warnings=tuple(warnings),
        support=support,
    )


def verify_text(
    text: str,
    corpus: LegalCorpus,
    *,
    allowed_chunk_ids: Collection[str] | None = None,
    support_checker: SupportChecker | None = None,
) -> VerificationReport:
    """Extract every citation in ``text`` and check each one.

    Args:
        text: The draft (English, Hindi or Hinglish).
        corpus: The verified Act.
        allowed_chunk_ids: Chunk ids such as ``"s34.2"`` that the draft may cite
            (typically ``RetrievalResult.chunk_ids`` plus any ids a deterministic
            issue map adds). ``None`` skips this check, and the report says so.
        support_checker: Optional heuristic claim-to-provision check.
    """
    allowed = _allowed_pairs(allowed_chunk_ids) if allowed_chunk_ids is not None else None
    checks = tuple(
        check_citation(citation, corpus, allowed=allowed, support_checker=support_checker)
        for citation in extract_citations(text)
    )
    return VerificationReport(checks=checks, retrieved_set_checked=allowed is not None)
