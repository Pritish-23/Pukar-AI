"""Tests for the retrieval evaluation script (eval/run_retrieval_eval.py).

The script is not part of the installed package, so it is loaded here by file
path. Everything uses fake searchers; nothing loads BGE-M3 or touches the network.
"""

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from pukar.legal_rag.index import IndexStaleError
from pukar.legal_rag.retrieve import LegalRetriever, RetrievalResult, RetrievedChunk

SCRIPT = Path(__file__).resolve().parents[2] / "eval" / "run_retrieval_eval.py"
QUERIES = Path(__file__).resolve().parents[2] / "eval" / "retrieval_queries.json"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("run_retrieval_eval", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


ev = load_script()


def chunk(section: str, label: str = "", *, score: float = 0.5) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=f"s{section}.{label}" if label else f"s{section}",
        section_number=section,
        subsection_label=label,
        heading="Heading.",
        chapter="IV",
        page=1,
        text="text",
        score=score,
        superseded_money_note="",
    )


def case(
    case_id: str = "q1",
    *,
    sections: tuple[str, ...] = ("69",),
    chunks: tuple[str, ...] = (),
    style: str = "english",
    issue: str = "limitation",
) -> Any:
    return ev.QueryCase(
        id=case_id,
        issue=issue,
        style=style,
        query=f"question {case_id}",
        expected_sections=sections,
        expected_chunks=chunks,
    )


def result(a_case: Any, rank: int | None, score: float = 0.6, latency: float = 10.0) -> Any:
    return ev.CaseResult(
        case=a_case, rank=rank, top_score=score, top_citations=("Section 1",), latency_ms=latency
    )


class FakeSearcher:
    """Returns a scripted list of chunks for each query text."""

    def __init__(self, script: dict[str, list[RetrievedChunk]]) -> None:
        self._script = script
        self.asked: list[tuple[str, int]] = []

    def search(self, query: str, *, top_k: int) -> RetrievalResult:
        self.asked.append((query, top_k))
        return RetrievalResult(query=query, chunks=tuple(self._script.get(query, [])))


# ------------------------------------------------------------ loading the labelled set


def test_the_committed_query_set_is_well_formed() -> None:
    cases = ev.load_cases(QUERIES)
    assert len(cases) == 66
    assert sum(1 for c in cases if c.is_off_topic) == 4
    assert {c.style for c in cases} == {"english", "hinglish", "hindi"}
    assert len({c.id for c in cases}) == 66


def write_queries(tmp_path: Path, queries: list[dict[str, Any]]) -> Path:
    path = tmp_path / "queries.json"
    path.write_text(json.dumps({"queries": queries}), encoding="utf-8")
    return path


def raw_query(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "q1",
        "issue": "limitation",
        "style": "english",
        "query": "How long?",
        "expected_sections": ["69"],
        "expected_chunks": [],
    }
    return {**base, **overrides}


def test_a_query_missing_a_field_is_refused(tmp_path: Path) -> None:
    incomplete = raw_query()
    del incomplete["expected_chunks"]
    with pytest.raises(ValueError, match=r"missing \['expected_chunks'\]"):
        ev.load_cases(write_queries(tmp_path, [incomplete]))


def test_an_unknown_style_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="unknown style 'klingon'"):
        ev.load_cases(write_queries(tmp_path, [raw_query(style="klingon")]))


def test_duplicate_ids_are_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="ids must be unique"):
        ev.load_cases(write_queries(tmp_path, [raw_query(), raw_query()]))


# ------------------------------------------------------------ relevance and ranks


def test_a_chunk_is_relevant_by_section_or_by_its_own_id() -> None:
    by_section = case(sections=("69",))
    assert ev.is_relevant(by_section, chunk("69", "2"))
    assert not ev.is_relevant(by_section, chunk("70"))
    by_chunk = case(sections=(), chunks=("s2.10",))
    assert ev.is_relevant(by_chunk, chunk("2", "10"))
    assert not ev.is_relevant(by_chunk, chunk("2", "11"))


def test_first_relevant_rank_is_one_based_and_none_when_absent() -> None:
    a_case = case(sections=("69",))
    assert ev.first_relevant_rank(a_case, [chunk("1"), chunk("2"), chunk("69", "1")]) == 3
    assert ev.first_relevant_rank(a_case, [chunk("69", "1"), chunk("69", "2")]) == 1
    assert ev.first_relevant_rank(a_case, [chunk("1"), chunk("2")]) is None
    assert ev.first_relevant_rank(a_case, []) is None


# ------------------------------------------------------------ running the cases


def test_evaluate_scores_each_query_and_asks_for_the_maximum_depth() -> None:
    hit = case("hit", sections=("69",))
    miss = case("miss", sections=("39",))
    off = case("off", sections=(), chunks=())
    searcher = FakeSearcher(
        {
            hit.query: [chunk("1", score=0.7), chunk("69", "1", score=0.6)],
            miss.query: [chunk("5", score=0.5)],
            off.query: [chunk("9", score=0.4)],
        }
    )
    results = ev.evaluate(searcher, [hit, miss, off])
    assert [r.rank for r in results] == [2, None, None]
    assert [r.top_score for r in results] == [0.7, 0.5, 0.4]
    assert results[0].top_citations == ("Section 1", "Section 69(1)")
    assert all(r.latency_ms >= 0 for r in results)
    assert {top_k for _, top_k in searcher.asked} == {ev.MAX_K}


def test_a_query_with_no_results_scores_zero() -> None:
    only = case("none")
    [scored] = ev.evaluate(FakeSearcher({}), [only])
    assert scored.rank is None
    assert scored.top_score == 0.0
    assert scored.top_citations == ()


# ------------------------------------------------------------ metrics


def sample_results() -> list[Any]:
    return [
        result(case("a", style="english"), rank=1, score=0.8),
        result(case("b", style="hinglish"), rank=3, score=0.6),
        result(case("c", style="hindi"), rank=None, score=0.4),
        result(case("d", sections=(), style="english", issue="off-topic"), rank=None, score=0.5),
    ]


def test_hit_rate_counts_only_in_scope_queries() -> None:
    results = sample_results()
    assert ev.hit_rate(results, 1) == (1, 3)
    assert ev.hit_rate(results, 3) == (2, 3)
    assert ev.hit_rate(results, 10) == (2, 3)


def test_mean_reciprocal_rank_rewards_early_hits() -> None:
    assert ev.mean_reciprocal_rank(sample_results()) == pytest.approx((1 + 1 / 3 + 0) / 3)
    assert ev.mean_reciprocal_rank([]) == 0.0


@pytest.mark.parametrize(
    ("values", "fraction", "expected"),
    [
        ([], 0.95, 0.0),
        ([5.0], 0.95, 5.0),
        ([1.0, 2.0, 3.0, 4.0], 0.5, 2.0),
        ([4.0, 1.0, 3.0, 2.0], 0.95, 4.0),
    ],
)
def test_percentile_uses_the_nearest_rank(
    values: list[float], fraction: float, expected: float
) -> None:
    assert ev.percentile(values, fraction) == expected


def test_score_separation_compares_in_scope_with_the_best_off_topic_score() -> None:
    separation = ev.score_separation(sample_results())
    assert separation["in_scope_min"] == 0.4
    assert separation["in_scope_median"] == 0.6
    assert separation["in_scope_max"] == 0.8
    assert separation["off_topic_max"] == 0.5
    assert separation["in_scope_above_best_off_topic"] == 2
    assert separation["in_scope_total"] == 3


def test_score_separation_handles_empty_input() -> None:
    separation = ev.score_separation([])
    assert separation["in_scope_total"] == 0
    assert separation["off_topic_max"] == 0.0


def test_summarise_groups_by_style_and_issue_and_leaves_out_off_topic_issues() -> None:
    summary = ev.summarise(sample_results())
    assert summary["overall"]["queries"] == 3
    assert summary["overall"]["hits"] == {"@1": 1, "@3": 2, "@5": 2, "@10": 2}
    assert summary["by_style"]["english"]["queries"] == 1
    assert summary["by_style"]["hinglish"]["hits"]["@3"] == 1
    assert "off-topic" not in summary["by_issue"]
    assert summary["by_issue"]["limitation"]["queries"] == 3
    assert summary["latency_ms"]["p50"] == 10.0


# ------------------------------------------------------------ the printed report


def test_report_lists_the_table_and_each_miss() -> None:
    results = sample_results()
    report = ev.format_report(results, ev.summarise(results))
    assert "RETRIEVAL EVALUATION" in report
    assert "ALL" in report
    assert "hit@5" in report
    assert "in-scope queries scoring above the best off-topic query: 2/3" in report
    assert "[hindi] c: wanted 69; not in top 10" in report
    assert "top 3: Section 1" in report


def test_report_says_none_when_nothing_missed() -> None:
    results = [result(case("a"), rank=1)]
    report = ev.format_report(results, ev.summarise(results))
    assert "MISSED AT 5" in report
    assert "  none" in report


def test_a_hit_at_rank_six_still_counts_as_missed_at_five() -> None:
    results = [result(case("late"), rank=6)]
    report = ev.format_report(results, ev.summarise(results))
    assert "first relevant at rank 6" in report


# ------------------------------------------------------------ command line


def patch_retriever(monkeypatch: pytest.MonkeyPatch, searcher: FakeSearcher) -> None:
    monkeypatch.setattr(LegalRetriever, "from_disk", classmethod(lambda cls, *a, **k: searcher))


def test_main_prints_the_report_and_writes_json_when_asked(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    queries = write_queries(tmp_path, [raw_query()])
    patch_retriever(monkeypatch, FakeSearcher({"How long?": [chunk("69", "1", score=0.7)]}))
    out = tmp_path / "results.json"
    code = ev.main(["--queries", str(queries), "--out", str(out)])
    printed = capsys.readouterr().out
    assert code == 0
    assert "RETRIEVAL EVALUATION" in printed
    assert f"results written to {out}" in printed
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved["summary"]["overall"]["hits"]["@1"] == 1
    assert saved["cases"][0]["id"] == "q1"
    assert saved["cases"][0]["rank"] == 1


def test_main_reports_a_missing_query_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert ev.main(["--queries", str(tmp_path / "nope.json")]) == 1
    assert capsys.readouterr().out.startswith("error: ")


def test_main_reports_a_stale_index(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def refuse(cls: type, *args: Any, **kwargs: Any) -> Any:
        raise IndexStaleError("no index found at x. Rebuild it")

    monkeypatch.setattr(LegalRetriever, "from_disk", classmethod(refuse))
    assert ev.main(["--queries", str(write_queries(tmp_path, [raw_query()]))]) == 1
    assert "error: no index found" in capsys.readouterr().out