"""Tests for the Act PDF parser (build plan, Step 2.1).

The unit tests use small fake page fragments, so they never need the real PDF,
the network or a model. One extra regression test parses the real Act and is
skipped automatically when ``data/raw/cpa2019.pdf`` is not on this machine
(for example in CI, where the PDF is git-ignored).
"""

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from pukar.legal_rag import corpus
from pukar.legal_rag.corpus import (
    EXPECTED_SECTION_COUNT,
    CorpusError,
    _clean_page,
    _finalise,
    _Fragment,
    _group_headings,
    _is_margin,
    _join_wrapped,
    _margin_lines,
    _PageContent,
    _split_sections,
    _split_subsections,
    _trim_first_page,
    _trim_last_page,
    build_corpus,
    main,
    parse_act_pdf,
)

REAL_PDF = Path("data/raw/cpa2019.pdf")
BODY_SIZE = 10.0
MARGIN_SIZE = 8.0
LEFT_X = 58.0
RIGHT_X = 486.0
BODY_X = 141.0
PAGE_TOP = 700.0


def frag(text: str, *, x: float, y: float, size: float = BODY_SIZE) -> _Fragment:
    return _Fragment(x=x, y=y, size=size, text=text)


def page(body: list[str], headings: list[str]) -> _PageContent:
    return _PageContent(body_lines=body, margin_headings=headings)


# ------------------------------------------------------------ margin detection


@pytest.mark.parametrize(
    ("x", "size", "expected"),
    [
        (LEFT_X, MARGIN_SIZE, True),  # even page: heading in the left margin
        (RIGHT_X, MARGIN_SIZE, True),  # odd page: heading in the right margin
        (BODY_X, MARGIN_SIZE, False),  # small type but inside the body column
        (LEFT_X, BODY_SIZE, False),  # body-size text in the margin area
        (300.0, BODY_SIZE, False),  # ordinary body text
    ],
)
def test_is_margin_uses_size_and_position(x: float, size: float, expected: bool) -> None:
    assert _is_margin(frag("Limitation\n", x=x, y=PAGE_TOP, size=size)) is expected


def test_blank_fragment_is_never_margin() -> None:
    assert _is_margin(frag("\n", x=LEFT_X, y=PAGE_TOP, size=MARGIN_SIZE)) is False


# ------------------------------------------------------------ margin line grouping


def test_margin_lines_read_top_to_bottom_and_merge_same_line_pieces() -> None:
    fragments = [
        frag("order.\n", x=RIGHT_X, y=500.0, size=MARGIN_SIZE),
        frag("Power to set\n", x=RIGHT_X, y=520.0, size=MARGIN_SIZE),
        frag("aside ", x=RIGHT_X, y=510.0, size=MARGIN_SIZE),
        frag("ex parte\n", x=RIGHT_X + 20, y=510.0, size=MARGIN_SIZE),
    ]
    assert _margin_lines(fragments) == ["Power to set", "aside ex parte", "order."]


# ------------------------------------------------------------ heading grouping


def test_group_headings_ends_a_heading_at_the_full_stop() -> None:
    lines = ["Short title,", "extent,", "application.", "Definitions."]
    assert _group_headings(lines) == ["Short title, extent, application.", "Definitions."]


def test_group_headings_glues_a_hyphen_split_word() -> None:
    lines = ["Penalty for", "non-", "compliance of", "order."]
    assert _group_headings(lines) == ["Penalty for non-compliance of order."]


def test_group_headings_ignores_page_footer_lines() -> None:
    assert _group_headings(["MGIPMRND—2606GI(S3)—09-08-2019."]) == []


def test_group_headings_rejects_an_unfinished_heading() -> None:
    with pytest.raises(CorpusError, match="closing full stop"):
        _group_headings(["Limitation", "period"])


# ------------------------------------------------------------ one page


def test_clean_page_drops_footnote_refs_that_share_a_line_with_a_heading() -> None:
    """Regression: '2 of 1974.' once merged into 'Appeal against' on page 29."""
    fragments = [
        frag("73. ", x=BODY_X, y=300.0),
        frag("Notwithstanding the Code.\n", x=BODY_X + 12, y=300.0),
        frag("Appeal against\n", x=RIGHT_X, y=244.6, size=MARGIN_SIZE),
        frag("2 of 1974.", x=LEFT_X, y=244.4, size=MARGIN_SIZE),
        frag("order passed\n", x=RIGHT_X, y=235.0, size=MARGIN_SIZE),
        frag("under section 72.\n", x=RIGHT_X, y=225.4, size=MARGIN_SIZE),
    ]
    cleaned = _clean_page(29, fragments)
    assert cleaned.margin_headings == ["Appeal against order passed under section 72."]
    assert cleaned.body_lines == ["73. Notwithstanding the Code."]


def test_clean_page_removes_gazette_page_headers() -> None:
    fragments = [
        frag("12 THE GAZETTE OF INDIA EXTRAORDINARY [P ART II—\n", x=118.0, y=766.0),
        frag("(3) Something real.\n", x=BODY_X, y=737.0),
    ]
    assert _clean_page(12, fragments).body_lines == ["(3) Something real."]


def test_trim_first_page_keeps_only_the_act_text() -> None:
    lines = [
        "THE CONSUMER PROTECTION ACT, 2019",
        "CHAPTER I",
        "PRELIMINARY",
        "1. (1) This Act may be called the Consumer Protection Act, 2019.",
        "MINISTRY OF LAW AND JUSTICE",
        "jftLVªh lañ Mhñ",
    ]
    assert _trim_first_page(lines) == lines[1:4]


def test_trim_first_page_fails_loudly_when_the_layout_changes() -> None:
    with pytest.raises(CorpusError, match="Page 1 layout changed"):
        _trim_first_page(["no chapter here"])


def test_trim_last_page_cuts_at_the_signature_rule() -> None:
    lines = ["(3) The mention of particular matters.", "————", "DR. G. NARAYANA RAJU,"]
    assert _trim_last_page(lines) == ["(3) The mention of particular matters."]
    assert _trim_last_page(["only body"]) == ["only body"]


# ------------------------------------------------------------ text joining


def test_join_wrapped_glues_hyphens_and_tidies_bracket_spacing() -> None:
    assert _join_wrapped(["sub-", "section", "( 1), a complaint"]) == "sub-section (1), a complaint"


# ------------------------------------------------------------ sub-sections


def test_split_subsections_follows_the_numbering() -> None:
    lines = [
        "(1) First part",
        "continues here.",
        "(a) a clause",
        "(2) Second part",
        "(5) not the next number, so part of (2)",
    ]
    parts = _split_subsections(lines)
    assert [part["label"] for part in parts] == ["1", "2"]
    assert parts[0]["clause_labels"] == ["a"]
    assert "(5) not the next number" in parts[1]["text"]


def test_split_subsections_keeps_a_preamble_and_plain_sections() -> None:
    preamble = _split_subsections(["In this Act,—", '(1) "advertisement" means'])
    assert [part["label"] for part in preamble] == ["", "1"]
    plain = _split_subsections(["The objects of the Central Council shall be."])
    assert [part["label"] for part in plain] == [""]


# ------------------------------------------------------------ sections


def test_split_sections_matches_headings_in_order_and_tracks_chapters() -> None:
    pages = [
        page(
            ["CHAPTER I", "PRELIMINARY", "1. (1) Short title.", "2. In this Act,"], ["One.", "Two."]
        ),
        page(["more of section two", "CHAPTER II", "COUNCILS", "3. (1) Council."], ["Three."]),
    ]
    sections = _split_sections(pages)
    assert [s["number"] for s in sections] == ["1", "2", "3"]
    assert [s["heading"] for s in sections] == ["One.", "Two.", "Three."]
    assert [s["chapter"] for s in sections] == ["I", "I", "II"]
    assert sections[2]["chapter_title"] == "COUNCILS"
    assert "more of section two" in " ".join(sections[1]["_lines"])


def test_split_sections_ignores_a_number_that_is_not_next_in_sequence() -> None:
    pages = [page(["1. (1) Start.", "5. a stray numbered line", "2. Next."], ["One.", "Two."])]
    sections = _split_sections(pages)
    assert [s["number"] for s in sections] == ["1", "2"]
    assert "5. a stray numbered line" in sections[0]["_lines"]


def test_split_sections_fails_when_headings_do_not_match_sections() -> None:
    with pytest.raises(CorpusError, match="Page 1: 2 sections start but 1 margin headings"):
        _split_sections([page(["1. A.", "2. B."], ["Only one."])])


def test_finalise_flags_only_the_sections_with_superseded_money_limits() -> None:
    raw = [
        {
            "number": n,
            "heading": f"H{n}.",
            "chapter": "IV",
            "chapter_title": "T",
            "page": 1,
            "_lines": ["(1) text"],
        }
        for n in ("34", "35", "47", "58", "69")
    ]
    notes = {s["number"]: s["superseded_money_note"] for s in _finalise(raw)}
    assert [n for n, note in notes.items() if note] == ["34", "47", "58"]
    assert "jurisdiction.yaml" in str(notes["34"])


# ------------------------------------------------------------ whole-document guards


def fake_sections(count: int) -> list[dict[str, Any]]:
    return [
        {
            "number": str(n),
            "heading": f"Heading {n}.",
            "chapter": "I",
            "chapter_title": "T",
            "page": 1,
            "text": f"text {n}",
            "subsections": [{"label": "", "text": f"text {n}", "clause_labels": []}],
            "superseded_money_note": None,
        }
        for n in range(1, count + 1)
    ]


def test_parse_act_pdf_rejects_the_wrong_section_count(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    class FakeReader:
        def __init__(self, _path: str) -> None:
            self.pages: list[object] = []

    monkeypatch.setattr(corpus, "PdfReader", FakeReader)
    monkeypatch.setattr(corpus, "_split_sections", lambda _pages: [])
    with pytest.raises(CorpusError, match="Expected 107 sections, got 0"):
        parse_act_pdf(tmp_path / "unused.pdf")


def test_build_corpus_records_the_source_fingerprint_and_leaves_it_unverified(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pdf = tmp_path / "act.pdf"
    pdf.write_bytes(b"fake pdf bytes")
    monkeypatch.setattr(corpus, "parse_act_pdf", lambda _path: fake_sections(3))
    result = build_corpus(
        pdf,
        source_url="https://example.gov.in/act.pdf",
        retrieved_on=date(2026, 12, 15),
        version="1.0.0",
    )
    meta = result["metadata"]
    assert meta["source_sha256"] == corpus.file_sha256(pdf)
    assert meta["retrieved_on"] == "2026-12-15"
    assert meta["verified_on"] is None
    assert len(result["sections"]) == 3


def test_main_prints_a_summary_and_writes_json_only_when_asked(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    pdf = tmp_path / "act.pdf"
    pdf.write_bytes(b"fake pdf bytes")
    monkeypatch.setattr(
        corpus, "parse_act_pdf", lambda _path: fake_sections(EXPECTED_SECTION_COUNT)
    )
    out = tmp_path / "sections.json"

    assert main(["--pdf", str(pdf), "--retrieved-on", "2026-12-15"]) == 0
    assert "sections parsed : 107 (expected 107)" in capsys.readouterr().out
    assert not out.exists()

    assert main(["--pdf", str(pdf), "--retrieved-on", "2026-12-15", "--out", str(out)]) == 0
    written = json.loads(out.read_text(encoding="utf-8"))
    assert len(written["sections"]) == EXPECTED_SECTION_COUNT


# ------------------------------------------------------------ the real Act (local only)


@pytest.mark.skipif(not REAL_PDF.exists(), reason="data/raw/cpa2019.pdf is not on this machine")
def test_real_act_parses_into_107_sections_with_the_key_provisions() -> None:
    sections = {s["number"]: s for s in parse_act_pdf(REAL_PDF)}
    assert len(sections) == EXPECTED_SECTION_COUNT
    assert sections["69"]["heading"] == "Limitation period."
    assert "within two years" in sections["69"]["text"]
    assert sections["34"]["heading"] == "Jurisdiction of District Commission."
    assert len(sections["34"]["subsections"]) == 3
    assert sections["34"]["superseded_money_note"] is not None
    assert sections["2"]["chapter"] == "I"
    assert sections["107"]["heading"] == "Repeal and savings."
