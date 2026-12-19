"""Tests for the typed corpus loader (build plan, Phase 2 support module).

Most tests build tiny corpora in a temporary folder. A few load the real,
committed ``config/legal/cpa2019_sections.json`` to guard the legal text itself.
Nothing here touches the network or a model.
"""

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from pukar.config_loader import CONFIG_DIR_ENV_VAR
from pukar.legal_rag.models import (
    CORPUS_FILENAME,
    CorpusLoadError,
    LegalCorpus,
    default_corpus_path,
    load_corpus,
)

REAL_SECTION_COUNT = 107
SUPERSEDED_SECTIONS = {"34", "47", "58"}
SHA = "0" * 64


def make_section(number: int) -> dict[str, Any]:
    return {
        "number": str(number),
        "heading": f"Heading {number}.",
        "chapter": "I",
        "chapter_title": "PRELIMINARY",
        "page": 1,
        "text": f"(1) text of section {number}",
        "subsections": [{"label": "1", "text": f"text of section {number}", "clause_labels": []}],
        "superseded_money_note": None,
    }


def make_corpus(count: int = 3, *, verified: bool = True) -> dict[str, Any]:
    return {
        "metadata": {
            "act": "Test Act",
            "version": "1.0.0",
            "source_url": "https://example.gov.in/act.pdf",
            "source_sha256": SHA,
            "source_description": "A tiny test corpus.",
            "retrieved_on": "2026-12-15",
            "verified_on": "2026-12-16" if verified else None,
            "verification_notes": "Made for tests.",
            "section_count": count,
        },
        "sections": [make_section(n) for n in range(1, count + 1)],
    }


def write_corpus(folder: Path, document: dict[str, Any]) -> Path:
    path = folder / CORPUS_FILENAME
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


# ------------------------------------------------------------ a valid small corpus


def test_a_valid_corpus_loads_and_answers_lookups(tmp_path: Path) -> None:
    corpus = load_corpus(write_corpus(tmp_path, make_corpus(3)))
    assert [s.number for s in corpus.sections] == ["1", "2", "3"]
    section = corpus.section("2")
    assert section is not None
    assert section.heading == "Heading 2."
    assert section.subsection("1") is not None
    assert section.subsection("9") is None


def test_lookup_of_a_section_the_act_does_not_have_returns_none(tmp_path: Path) -> None:
    corpus = load_corpus(write_corpus(tmp_path, make_corpus(3)))
    assert corpus.section("0") is None
    assert corpus.section("4") is None
    assert corpus.section("187") is None
    assert corpus.section("") is None


def test_models_are_immutable(tmp_path: Path) -> None:
    corpus = load_corpus(write_corpus(tmp_path, make_corpus(2)))
    with pytest.raises(ValidationError):
        corpus.metadata.version = "9.9.9"  # type: ignore[misc]


# ------------------------------------------------------------ refusing bad files


def test_an_unverified_corpus_is_refused_by_default(tmp_path: Path) -> None:
    path = write_corpus(tmp_path, make_corpus(2, verified=False))
    with pytest.raises(CorpusLoadError, match="has not been verified"):
        load_corpus(path)


def test_an_unverified_corpus_can_be_loaded_when_explicitly_allowed(tmp_path: Path) -> None:
    path = write_corpus(tmp_path, make_corpus(2, verified=False))
    assert load_corpus(path, require_verified=False).metadata.verified_on is None


def test_a_missing_file_is_reported(tmp_path: Path) -> None:
    with pytest.raises(CorpusLoadError, match="cannot read corpus"):
        load_corpus(tmp_path / "nope.json")


def test_invalid_json_is_reported(tmp_path: Path) -> None:
    path = tmp_path / CORPUS_FILENAME
    path.write_text("{ not json", encoding="utf-8")
    with pytest.raises(CorpusLoadError, match="not valid JSON"):
        load_corpus(path)


def test_a_gap_in_section_numbers_is_refused(tmp_path: Path) -> None:
    document = make_corpus(3)
    del document["sections"][1]
    document["metadata"]["section_count"] = 2
    with pytest.raises(CorpusLoadError, match="in order with none missing"):
        load_corpus(write_corpus(tmp_path, document))


def test_a_section_count_that_disagrees_with_the_metadata_is_refused(tmp_path: Path) -> None:
    document = make_corpus(3)
    document["metadata"]["section_count"] = 4
    with pytest.raises(CorpusLoadError, match="metadata says 4 sections but the file has 3"):
        load_corpus(write_corpus(tmp_path, document))


def test_unknown_keys_are_refused(tmp_path: Path) -> None:
    document = make_corpus(2)
    document["sections"][0]["invented_field"] = "oops"
    with pytest.raises(CorpusLoadError, match="invalid corpus"):
        load_corpus(write_corpus(tmp_path, document))


@pytest.mark.parametrize(
    ("path_in_document", "bad_value"),
    [
        (("metadata", "source_sha256"), "not-a-hash"),
        (("metadata", "source_url"), "http://insecure.example/act.pdf"),
        (("metadata", "version"), "one"),
        (("sections", 0, "number"), "one"),
        (("sections", 0, "heading"), ""),
        (("sections", 0, "page"), 0),
    ],
)
def test_malformed_values_are_refused(
    tmp_path: Path, path_in_document: tuple[str | int, ...], bad_value: object
) -> None:
    document = copy.deepcopy(make_corpus(2))
    target: Any = document
    for key in path_in_document[:-1]:
        target = target[key]
    target[path_in_document[-1]] = bad_value
    with pytest.raises(CorpusLoadError, match="invalid corpus"):
        load_corpus(write_corpus(tmp_path, document))


# ------------------------------------------------------------ where the file lives


def test_default_path_honours_the_config_dir_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(CONFIG_DIR_ENV_VAR, str(tmp_path))
    assert default_corpus_path() == tmp_path / "legal" / CORPUS_FILENAME


def test_load_corpus_without_a_path_uses_the_override_folder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "legal").mkdir()
    write_corpus(tmp_path / "legal", make_corpus(2))
    monkeypatch.setenv(CONFIG_DIR_ENV_VAR, str(tmp_path))
    assert len(load_corpus().sections) == 2


# ------------------------------------------------------------ the real, committed Act


@pytest.fixture(scope="module")
def real_corpus() -> LegalCorpus:
    return load_corpus()


def test_real_corpus_is_complete_and_verified(real_corpus: LegalCorpus) -> None:
    assert len(real_corpus.sections) == REAL_SECTION_COUNT
    assert real_corpus.metadata.verified_on is not None
    assert real_corpus.metadata.section_count == REAL_SECTION_COUNT


def test_real_corpus_key_provisions(real_corpus: LegalCorpus) -> None:
    limitation = real_corpus.section("69")
    assert limitation is not None
    assert limitation.heading == "Limitation period."
    assert "within two years" in limitation.text
    assert limitation.subsection("2") is not None
    jurisdiction = real_corpus.section("34")
    assert jurisdiction is not None
    assert jurisdiction.subsection("2") is not None
    assert real_corpus.section("108") is None


def test_real_corpus_flags_exactly_the_sections_with_superseded_money_limits(
    real_corpus: LegalCorpus,
) -> None:
    flagged = {s.number for s in real_corpus.sections if s.superseded_money_note}
    assert flagged == SUPERSEDED_SECTIONS


def test_real_corpus_every_section_has_a_heading_and_text(real_corpus: LegalCorpus) -> None:
    for section in real_corpus.sections:
        assert section.heading.endswith("."), section.number
        assert section.text.strip(), section.number
        assert section.subsections, section.number
