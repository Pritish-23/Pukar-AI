"""Tests for ``eval/run_retrieval_eval.py``: the scoring maths and the query set.

A fake searcher stands in for the index, so no embedding model is needed.
"""

import importlib.util
import json
import sys
from collections import Counter
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from pukar.legal_rag.index import LegalIndexError, build_chunks
from pukar.legal_rag.models import load_corpus
from pukar.legal_rag.retrieve import RetrievalResult, RetrievedChunk

ROOT = Path(__file__).resolve().parents[2]


def _load_script() -> ModuleType:
    """Import the scorer by path, because ``eval/`` is not a package."""
    spec = importlib.util.spec_from_file_location(
        "run_retrieval_eval", ROOT / "eval" / "run_retrieval_eval.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look the module up here
    spec.loader.exec_module(module)
    return module


scorer = _load_script()


def _chunk(section: str, label: str = "1", score: float = 0.5) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=f"s{section}.{label}",
        section_number=section,
        subsection_label=label,
        heading="Heading",
        chapter="I",
        page=1,
        text="text",
        score=score,
        superseded_money_note="",
    )


class FakeSearcher:
    """Returns a fixed answer for each query."""

    def __init__(self, answers: dict[str, tuple[RetrievedChunk, ...]]) -> None:
        self._answers = answers

    def search(self, query: str, *, top_k: int) -> RetrievalResult:
        return RetrievalResult(query=query, chunks=self._answers.get(query, ())[:top_k])


def _case(
    name: str,
    style: str = "english",
    sections: tuple[str, ...] = (),
    chunks: tuple[str, ...] = (),
) -> Any:
    return scorer.QueryCase(name, "limitation", style, name, sections, chunks)


def _results() -> list[Any]:
    """Three in-scope queries (hit at rank 1, rank 2, never) and one off-topic."""
    cases = [
        _case("first", sections=("69",)),
        _case("second", "hinglish", sections=("69",)),
        _case("missed", "hindi", sections=("69",)),
        _case("off"),
    ]
    searcher = FakeSearcher(
        {
            "first": (_chunk("69", score=0.9),),
            "second": (_chunk("35", score=0.8), _chunk("69", score=0.7)),
            "missed": (_chunk("35", score=0.3),),
            "off": (_chunk("2", score=0.6),),
        }
    )
    results: list[Any] = scorer.evaluate(searcher, cases)
    return results


def test_a_chunk_is_relevant_by_section_or_by_its_own_id() -> None:
    by_section = _case("a", sections=("39",))
    by_chunk = _case("b", chunks=("s39.1",))
    assert scorer.is_relevant(by_section, _chunk("39", "2"))
    assert scorer.is_relevant(by_chunk, _chunk("39", "1"))
    assert not scorer.is_relevant(by_chunk, _chunk("39", "2"))


def test_ranks_hit_rate_and_reciprocal_rank() -> None:
    results = _results()
    assert [r.rank for r in results] == [1, 2, None, None]
    assert scorer.hit_rate(results, 1) == (1, 3)
    assert scorer.hit_rate(results, 3) == (2, 3)
    assert scorer.mean_reciprocal_rank(results) == pytest.approx((1 + 0.5 + 0) / 3)


def test_off_topic_scores_are_kept_apart() -> None:
    separation = scorer.score_separation(_results())
    assert separation["off_topic_max"] == 0.6
    assert separation["in_scope_total"] == 3
    assert separation["in_scope_above_best_off_topic"] == 2


def test_the_summary_splits_by_style_and_the_report_lists_misses() -> None:
    results = _results()
    summary = scorer.summarise(results)
    assert summary["by_style"]["hinglish"]["hits"]["@1"] == 0
    assert summary["by_style"]["hinglish"]["hits"]["@3"] == 1
    assert summary["by_issue"]["limitation"]["queries"] == 3
    report = scorer.format_report(results, summary)
    missed = report.split("MISSED AT 5")[1]
    assert "missed: wanted 69; not in top 10" in missed
    assert "first:" not in missed


def test_empty_input_gives_zeros_instead_of_errors() -> None:
    assert scorer.mean_reciprocal_rank([]) == 0.0
    assert scorer.percentile([], 0.95) == 0.0
    assert scorer.percentile([10, 20, 30, 40], 0.95) == 40


@pytest.mark.parametrize(
    ("items", "message"),
    [
        ([{"id": "a"}], "missing"),
        ([{"style": "french"}], "unknown style"),
        ([{}, {}], "unique"),
    ],
)
def test_broken_query_files_are_refused(
    tmp_path: Path, items: list[dict[str, str]], message: str
) -> None:
    good: dict[str, Any] = {
        "id": "a",
        "issue": "limitation",
        "style": "english",
        "query": "q",
        "expected_sections": ["69"],
        "expected_chunks": [],
    }
    queries = items if message == "missing" else [{**good, **change} for change in items]
    path = tmp_path / "queries.json"
    path.write_text(json.dumps({"queries": queries}), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        scorer.load_cases(path)


def test_the_committed_queries_only_expect_provisions_that_exist() -> None:
    cases = scorer.load_cases(ROOT / "eval" / "retrieval_queries.json")
    corpus = load_corpus()
    chunk_ids = {chunk.chunk_id for chunk in build_chunks(corpus)}
    for case in cases:
        assert all(corpus.section(number) for number in case.expected_sections), case.id
        assert set(case.expected_chunks) <= chunk_ids, case.id
    assert Counter(case.style for case in cases) == {"english": 22, "hinglish": 22, "hindi": 22}
    assert sum(case.is_off_topic for case in cases) == 4


def test_main_prints_the_report_and_writes_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(scorer.LegalRetriever, "from_disk", lambda *_: FakeSearcher({}))
    out = tmp_path / "results.json"
    assert scorer.main(["--out", str(out)]) == 0
    assert "RETRIEVAL EVALUATION" in capsys.readouterr().out
    assert len(json.loads(out.read_text(encoding="utf-8"))["cases"]) == 66


def test_main_reports_a_missing_index(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail(*_: object) -> None:
        raise LegalIndexError("no index here")

    monkeypatch.setattr(scorer.LegalRetriever, "from_disk", fail)
    assert scorer.main([]) == 1
    assert "no index here" in capsys.readouterr().out
