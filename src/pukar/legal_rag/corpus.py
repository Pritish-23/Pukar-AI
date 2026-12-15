"""Parse the official Consumer Protection Act, 2019 PDF into structured sections.

Source: the Gazette of India (Extraordinary) copy of the Act, Department of
Consumer Affairs. In that layout the section headings are printed in the page
margin in an 8 pt font, detached from their sections. This module separates the
margin notes from the body text by font size and position, matches each heading
to the section that starts on the same page, and checks the result hard:
exactly 107 sections, in order, each with a heading.

This is the only place that reads the PDF. It makes no network calls and never
reads the clock: the caller supplies ``retrieved_on``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Final

from pypdf import PdfReader

EXPECTED_SECTION_COUNT: Final = 107
LAST_PAGE_NUMBER: Final = 40
MARGIN_FONT_SIZE: Final = 8.0
FONT_SIZE_TOLERANCE: Final = 0.3
LEFT_MARGIN_MAX_X: Final = 100.0
RIGHT_MARGIN_MIN_X: Final = 480.0
SAME_LINE_TOLERANCE: Final = 2.0

# Sections whose rupee limits were replaced by the 2021 Jurisdiction Rules.
# The Act text keeps the old figures, so drafts must never quote them.
SUPERSEDED_MONEY_SECTIONS: Final = {
    "34": "Rs. 1 crore limit in sub-section (1) is superseded; see config/legal/jurisdiction.yaml",
    "47": "Rs. 1 crore / Rs. 10 crore limits are superseded; see config/legal/jurisdiction.yaml",
    "58": "Rs. 10 crore limit is superseded; see config/legal/jurisdiction.yaml",
}

_GAZETTE_HEADER = re.compile(r"THE GAZETTE OF INDIA EXTRAORDINARY")
_FOOTNOTE_REF = re.compile(r"^\d+ of \d{4}\.$")
_CHAPTER_LINE = re.compile(r"^CHAPTER ([IVXL]+)$")
_SUBSECTION_START = re.compile(r"^\((\d+[A-Z]?)\)\s")
_CLAUSE_START = re.compile(r"^\(([a-z]{1,3})\)\s")
_PAREN_SPACING = re.compile(r"\(\s+|\s+\)")
_PAGE_ONE_END_MARKER = "MINISTRY OF LAW AND JUSTICE"
_LAST_PAGE_END_MARKER = "————"
_PAGE_FOOTER_PREFIXES: Final = ("MGIPMRND", "UPLOADED BY", "AND PUBLISHED BY")


class CorpusError(Exception):
    """The PDF did not parse into the structure we require."""


@dataclass(frozen=True)
class _Fragment:
    x: float
    y: float
    size: float
    text: str


@dataclass(frozen=True)
class _PageContent:
    body_lines: list[str]
    margin_headings: list[str]


def _page_fragments(page: Any) -> list[_Fragment]:
    """Collect text fragments with position and effective font size."""
    found: list[_Fragment] = []

    def visit(text: str, cm: list[float], tm: list[float], _font: Any, size: float) -> None:
        if not text:
            return
        x = tm[4] * cm[0] + cm[4]
        y = tm[5] * cm[3] + cm[5]
        effective = round((size or 0.0) * abs(tm[3] * cm[3]), 1)
        found.append(_Fragment(x=x, y=y, size=effective, text=text))

    page.extract_text(visitor_text=visit)
    return found


def _is_margin(fragment: _Fragment) -> bool:
    small = abs(fragment.size - MARGIN_FONT_SIZE) <= FONT_SIZE_TOLERANCE
    outside = fragment.x < LEFT_MARGIN_MAX_X or fragment.x >= RIGHT_MARGIN_MIN_X
    return small and outside and bool(fragment.text.strip())


def _is_footnote_ref(fragment: _Fragment) -> bool:
    """Margin cross-references such as '2 of 1974.' are not headings."""
    return bool(_FOOTNOTE_REF.match(fragment.text.strip()))


def _margin_lines(fragments: list[_Fragment]) -> list[str]:
    """Group margin fragments into printed lines, top of page first."""
    ordered = sorted(fragments, key=lambda f: (-f.y, f.x))
    lines: list[tuple[float, list[str]]] = []
    for fragment in ordered:
        if lines and abs(lines[-1][0] - fragment.y) <= SAME_LINE_TOLERANCE:
            lines[-1][1].append(fragment.text)
        else:
            lines.append((fragment.y, [fragment.text]))
    cleaned = [" ".join("".join(parts).split()) for _, parts in lines]
    return [line for line in cleaned if line]


def _group_headings(lines: list[str]) -> list[str]:
    """A margin heading ends with a full stop; wrapped lines do not."""
    headings: list[str] = []
    current: list[str] = []
    for line in lines:
        if line.startswith(_PAGE_FOOTER_PREFIXES):
            continue
        current.append(line)
        if line.endswith("."):
            headings.append(_join_wrapped(current))
            current = []
    if current:
        raise CorpusError(f"Margin heading without a closing full stop: {current!r}")
    return headings


def _body_lines(fragments: list[_Fragment]) -> list[str]:
    text = "".join(f.text for f in fragments if not _is_margin(f))
    return [line.strip() for line in text.split("\n") if line.strip()]


def _clean_page(page_number: int, fragments: list[_Fragment]) -> _PageContent:
    """Split one page into body lines and margin headings, minus page furniture."""
    margin = [f for f in fragments if _is_margin(f) and not _is_footnote_ref(f)]
    headings = _group_headings(_margin_lines(margin))
    lines = [line for line in _body_lines(fragments) if not _GAZETTE_HEADER.search(line)]
    if page_number == 1:
        lines = _trim_first_page(lines)
    if page_number == LAST_PAGE_NUMBER:
        lines = _trim_last_page(lines)
    return _PageContent(body_lines=lines, margin_headings=headings)


def _trim_first_page(lines: list[str]) -> list[str]:
    """Keep only the Act itself: from 'CHAPTER I' to before the Gazette notice."""
    try:
        start = next(i for i, line in enumerate(lines) if line == "CHAPTER I")
        end = next(i for i, line in enumerate(lines) if line.startswith(_PAGE_ONE_END_MARKER))
    except StopIteration as error:
        raise CorpusError("Page 1 layout changed: CHAPTER I or Gazette notice not found") from error
    return lines[start:end]


def _trim_last_page(lines: list[str]) -> list[str]:
    for index, line in enumerate(lines):
        if line.startswith(_LAST_PAGE_END_MARKER):
            return lines[:index]
    return lines


def _join_wrapped(lines: list[str]) -> str:
    """Join wrapped lines; a line ending in a hyphen is glued to the next."""
    text = ""
    for line in lines:
        if text.endswith("-"):
            text += line
        else:
            text += (" " if text else "") + line
    return _PAREN_SPACING.sub(lambda m: m.group(0).strip(), text)


def _split_subsections(lines: list[str]) -> list[dict[str, Any]]:
    """Split on sequential '(1)', '(2)' ... line starts; none means one block."""
    blocks: list[tuple[str, list[str]]] = []
    expected = 1
    for line in lines:
        match = _SUBSECTION_START.match(line)
        if match and match.group(1) == str(expected):
            blocks.append((match.group(1), [line]))
            expected += 1
        elif blocks:
            blocks[-1][1].append(line)
        else:
            blocks.append(("", [line]))
    result: list[dict[str, Any]] = []
    for label, block in blocks:
        clauses: list[str] = []
        for line in block:
            clause = _CLAUSE_START.match(line)
            if clause and clause.group(1) not in clauses:
                clauses.append(clause.group(1))
        result.append({"label": label, "text": _join_wrapped(block), "clause_labels": clauses})
    return result


def _split_sections(pages: list[_PageContent]) -> list[dict[str, Any]]:
    """Walk the pages in order, starting a section at each expected number."""
    sections: list[dict[str, Any]] = []
    chapter = ""
    chapter_title = ""
    expected = 1
    for page_index, page in enumerate(pages, start=1):
        starts_here: list[dict[str, Any]] = []
        lines = iter(page.body_lines)
        for line in lines:
            chapter_match = _CHAPTER_LINE.match(line)
            if chapter_match:
                chapter = chapter_match.group(1)
                chapter_title = next(lines, "")
                continue
            if line.startswith(f"{expected}. "):
                section: dict[str, Any] = {
                    "number": str(expected),
                    "chapter": chapter,
                    "chapter_title": chapter_title,
                    "page": page_index,
                    "_lines": [line[len(f"{expected}. ") :]],
                }
                sections.append(section)
                starts_here.append(section)
                expected += 1
            elif sections:
                sections[-1]["_lines"].append(line)
        if len(starts_here) != len(page.margin_headings):
            raise CorpusError(
                f"Page {page_index}: {len(starts_here)} sections start but "
                f"{len(page.margin_headings)} margin headings found "
                f"({page.margin_headings!r})"
            )
        for section, heading in zip(starts_here, page.margin_headings, strict=True):
            section["heading"] = heading
    return sections


def _finalise(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    finished: list[dict[str, Any]] = []
    for section in raw:
        lines = section.pop("_lines")
        subsections = _split_subsections(lines)
        number = section["number"]
        finished.append(
            {
                "number": number,
                "heading": section["heading"],
                "chapter": section["chapter"],
                "chapter_title": section["chapter_title"],
                "page": section["page"],
                "text": _join_wrapped(lines),
                "subsections": subsections,
                "superseded_money_note": SUPERSEDED_MONEY_SECTIONS.get(number),
            }
        )
    return finished


def parse_act_pdf(pdf_path: Path) -> list[dict[str, Any]]:
    """Parse the Act PDF into section dicts; raises CorpusError on any anomaly."""
    reader = PdfReader(str(pdf_path))
    pages = [_clean_page(n, _page_fragments(p)) for n, p in enumerate(reader.pages, start=1)]
    sections = _finalise(_split_sections(pages))
    if len(sections) != EXPECTED_SECTION_COUNT:
        raise CorpusError(f"Expected {EXPECTED_SECTION_COUNT} sections, got {len(sections)}")
    return sections


def file_sha256(pdf_path: Path) -> str:
    """SHA-256 of the source file, recorded so we know exactly what was parsed."""
    return hashlib.sha256(pdf_path.read_bytes()).hexdigest()


def build_corpus(
    pdf_path: Path, *, source_url: str, retrieved_on: date, version: str
) -> dict[str, Any]:
    """Return the full corpus document, metadata first, ready to dump as JSON."""
    return {
        "metadata": {
            "act": "The Consumer Protection Act, 2019 (No. 35 of 2019)",
            "version": version,
            "source_url": source_url,
            "source_sha256": file_sha256(pdf_path),
            "source_description": (
                "Gazette of India (Extraordinary), 9 August 2019, as published by the "
                "Department of Consumer Affairs. Original enacted text: later amendments, "
                "rules and notifications are not applied."
            ),
            "retrieved_on": retrieved_on.isoformat(),
            "verified_on": None,
            "verification_notes": "Parsed by pukar.legal_rag.corpus; awaiting owner spot-check.",
            "section_count": EXPECTED_SECTION_COUNT,
        },
        "sections": parse_act_pdf(pdf_path),
    }


DEFAULT_PDF_PATH: Final = Path("data/raw/cpa2019.pdf")
DEFAULT_SOURCE_URL: Final = (
    "https://consumeraffairs.gov.in/public/upload/files/CP%20Act%202019_1732700731.pdf"
)
DEFAULT_VERSION: Final = "1.0.0"
SUMMARY_SAMPLE: Final = ("2", "34", "69")


def _summary(corpus: dict[str, Any]) -> str:
    """A short human-readable report so the owner can eyeball the parse."""
    meta = corpus["metadata"]
    lines = [
        f"sections parsed : {len(corpus['sections'])} (expected {meta['section_count']})",
        f"source sha256   : {meta['source_sha256']}",
    ]
    by_number = {section["number"]: section for section in corpus["sections"]}
    for number in SUMMARY_SAMPLE:
        section = by_number[number]
        lines.append(
            f"s.{number} [{section['heading']}] chapter {section['chapter']}, "
            f"page {section['page']}, {len(section['subsections'])} part(s)"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """Command line entry: parse and print a summary; write JSON only with --out."""
    parser = argparse.ArgumentParser(description="Parse the Consumer Protection Act, 2019 PDF.")
    parser.add_argument("--pdf", type=Path, default=DEFAULT_PDF_PATH)
    parser.add_argument("--source-url", default=DEFAULT_SOURCE_URL)
    parser.add_argument(
        "--retrieved-on",
        type=date.fromisoformat,
        required=True,
        help="Date you downloaded the PDF (YYYY-MM-DD); the code never reads the clock.",
    )
    parser.add_argument("--version", default=DEFAULT_VERSION)
    parser.add_argument("--out", type=Path, default=None, help="Write the corpus JSON here.")
    args = parser.parse_args(argv)

    corpus = build_corpus(
        args.pdf, source_url=args.source_url, retrieved_on=args.retrieved_on, version=args.version
    )
    print(_summary(corpus))
    if args.out is not None:
        args.out.write_text(
            json.dumps(corpus, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"written         : {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
