"""Adversarial tests: the labelled drafts in ``eval/`` run against the verifier.

Only the deterministic parts run here (structural checks and BM25), so CI needs
no embedding model. The dense ranker is measured by ``eval/run_citation_eval.py``.

Known gaps are marked ``xfail(strict=True)``: when the parser learns to catch
one, its test fails as "unexpectedly passed" and the mark must be removed.
"""

import importlib.util
import json
import sys
from collections import Counter
from functools import lru_cache
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from pukar.legal_rag.citations import CitationStatus, extract_citations, verify_text
from pukar.legal_rag.models import LegalCorpus, load_corpus
from pukar.legal_rag.support import Bm25Ranker, TopKSupportChecker

ROOT = Path(__file__).resolve().parents[2]


def _load_script() -> ModuleType:
    """Import the scorer by path, because ``eval/`` is not a package."""
    spec = importlib.util.spec_from_file_location(
        "run_citation_eval", ROOT / "eval" / "run_citation_eval.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look the module up here
    spec.loader.exec_module(module)
    return module


scorer = _load_script()
DRAFTS = scorer.load_drafts(ROOT / "eval" / "citation_drafts.json")

# Other statutes that the structural checks currently read as this Act.
STATUTE_GAPS = {"o03", "o10"}
# Floors from the recorded run; a change that does worse must fail CI.
BM25_MIN_REJECTED = 44
BM25_MAX_FALSE_REJECTS = 3


@lru_cache(maxsize=1)
def _corpus() -> LegalCorpus:
    return load_corpus()


def _of(*categories: str) -> list[Any]:
    return [
        pytest.param(
            draft,
            id=draft.id,
            marks=[pytest.mark.xfail(strict=True, reason="statute name not recognised")]
            if draft.id in STATUTE_GAPS
            else [],
        )
        for draft in DRAFTS
        if draft.category in categories
    ]


def test_the_draft_set_is_balanced_and_complete() -> None:
    assert Counter(draft.category for draft in DRAFTS) == {
        "valid": 50,
        "unknown_section": 13,
        "wrong_subsection": 13,
        "wrong_claim": 12,
        "other_statute": 12,
    }
    assert len({draft.text for draft in DRAFTS}) == len(DRAFTS)


@pytest.mark.parametrize("draft", DRAFTS, ids=lambda draft: draft.id)
def test_exactly_the_labelled_citation_is_extracted(draft: Any) -> None:
    [citation] = extract_citations(draft.text)
    assert citation.section == draft.section


@pytest.mark.parametrize("draft", _of("valid"))
def test_structural_checks_pass_every_valid_draft(draft: Any) -> None:
    assert not scorer.judge(draft, _corpus(), None).rejected


@pytest.mark.parametrize("draft", _of("unknown_section", "wrong_subsection"))
def test_invented_provisions_are_rejected_for_the_right_reason(draft: Any) -> None:
    assert scorer.judge(draft, _corpus(), None).right_reason


@pytest.mark.parametrize("draft", _of("other_statute"))
def test_other_statutes_are_rejected(draft: Any) -> None:
    assert scorer.judge(draft, _corpus(), None).rejected


@pytest.mark.parametrize("draft", _of("wrong_claim"))
def test_structural_checks_alone_cannot_see_a_wrong_claim(draft: Any) -> None:
    """This limit is why the support check exists."""
    assert not scorer.judge(draft, _corpus(), None).rejected


@pytest.mark.parametrize("draft", _of("valid"))
def test_a_real_provision_that_was_not_retrieved_is_rejected(draft: Any) -> None:
    report = verify_text(draft.text, _corpus(), allowed_chunk_ids={"s107"})
    assert [c.status for c in report.checks] == [CitationStatus.NOT_IN_RETRIEVED_SET]


@pytest.mark.parametrize(
    ("text", "number"),
    [
        ("Section 69A applies.", "69A"),
        ("Section 69-A applies.", "69-A"),
        ("Section 43a of the Act applies.", "43a"),
        ("धारा 69क लागू है।", "69क"),
    ],
)
def test_a_lettered_section_the_act_lacks_is_unknown(text: str, number: str) -> None:
    [check] = verify_text(text, _corpus()).checks
    assert check.citation.section == number
    assert check.status is CitationStatus.UNKNOWN_SECTION


def test_a_range_ending_in_a_lettered_section_checks_both_ends() -> None:
    report = verify_text("Sections 35 to 37A apply.", _corpus())
    assert [(c.citation.section, c.status) for c in report.checks] == [
        ("35", CitationStatus.VALID),
        ("37A", CitationStatus.UNKNOWN_SECTION),
    ]


def test_a_hindi_word_typed_against_the_number_is_not_a_suffix() -> None:
    [check] = verify_text("धारा 69के तहत शिकायत दर्ज करें।", _corpus()).checks
    assert (check.citation.section, check.status) == ("69", CitationStatus.VALID)


def test_bm25_support_does_not_get_worse() -> None:
    checker = TopKSupportChecker(Bm25Ranker(_corpus()))
    summary = scorer.summarise(scorer.evaluate(DRAFTS, _corpus(), checker))
    assert summary["rejection"]["rejected"] >= BM25_MIN_REJECTED
    assert summary["false_reject"]["rejected"] <= BM25_MAX_FALSE_REJECTS


def test_a_draft_with_no_citation_counts_as_accepted() -> None:
    draft = scorer.Draft("x", "unknown_section", "english", "1", "Please refund the money.")
    outcome = scorer.judge(draft, _corpus(), None)
    assert outcome.reason == "not_extracted"
    assert not outcome.rejected


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"category": "made_up"}, "unknown category"),
        ({"style": "french"}, "unknown style"),
        ({"text": None}, "missing"),
        ({}, "unique"),
    ],
)
def test_broken_draft_files_are_refused(
    tmp_path: Path, change: dict[str, str | None], message: str
) -> None:
    good = {"id": "a", "category": "valid", "style": "english", "section": "69", "text": "t"}
    bad = {key: value for key, value in {**good, **change}.items() if value is not None}
    items = [bad, good] if not change else [bad]
    path = tmp_path / "drafts.json"
    path.write_text(json.dumps({"drafts": items}), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        scorer.load_drafts(path)


def test_the_uncertainty_range_stays_inside_zero_and_one() -> None:
    assert scorer.wilson(0, 0) == (0.0, 0.0)
    for hits in (0, 25, 50):
        low, high = scorer.wilson(hits, 50)
        assert 0.0 <= low <= hits / 50 <= high + 1e-9 <= 1.0 + 1e-9