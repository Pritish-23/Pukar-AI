"""Measure how well the retriever finds the right provisions of the Act.

Reads ``eval/retrieval_queries.json`` (consumer questions in English, Hinglish
and Devanagari Hindi, each with the sections that should come back), runs every
query against the real index, and reports:

* hit rate at 1, 3, 5 and 10: the share of queries where a relevant provision
  appears in the top k results;
* mean reciprocal rank (1 / rank of the first relevant result);
* the same numbers split by language style and by issue;
* the score range of in-scope versus off-topic queries, to see whether a
  "nothing relevant found" cut-off could be set from data;
* query latency.

Run it from the repo root:   python eval/run_retrieval_eval.py
The labels are drafted from the verified corpus and have not been reviewed by a
lawyer, so read the numbers as a guide, not a guarantee.
"""

import argparse
import json
import statistics
import sys
import time
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Protocol

from pukar.legal_rag.index import DEFAULT_INDEX_DIR, LegalIndexError
from pukar.legal_rag.models import CorpusLoadError
from pukar.legal_rag.retrieve import LegalRetriever, RetrievalResult, RetrievedChunk

QUERIES_PATH: Final = Path("eval/retrieval_queries.json")
CUTOFFS: Final = (1, 3, 5, 10)
MAX_K: Final = max(CUTOFFS)
SHOWN_CITATIONS: Final = 3
STYLES: Final = ("english", "hinglish", "hindi")
P95: Final = 0.95
REQUIRED_KEYS: Final = {"id", "issue", "style", "query", "expected_sections", "expected_chunks"}


class Searcher(Protocol):
    """Anything that can search, so tests can use a fake."""

    def search(self, query: str, *, top_k: int) -> RetrievalResult:
        """Return the closest provisions to ``query``."""
        ...


@dataclass(frozen=True)
class QueryCase:
    """One labelled question."""

    id: str
    issue: str
    style: str
    query: str
    expected_sections: tuple[str, ...]
    expected_chunks: tuple[str, ...]

    @property
    def is_off_topic(self) -> bool:
        """Off-topic queries expect nothing; they only show the score range."""
        return not self.expected_sections and not self.expected_chunks


@dataclass(frozen=True)
class CaseResult:
    """What one query returned, scored against its labels."""

    case: QueryCase
    rank: int | None
    top_score: float
    top_citations: tuple[str, ...]
    latency_ms: float


def load_cases(path: Path) -> list[QueryCase]:
    """Read and validate the labelled queries."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    cases: list[QueryCase] = []
    for item in raw["queries"]:
        missing = REQUIRED_KEYS - item.keys()
        if missing:
            raise ValueError(f"query {item.get('id', '?')!r} is missing {sorted(missing)}")
        if item["style"] not in STYLES:
            raise ValueError(f"query {item['id']!r} has unknown style {item['style']!r}")
        cases.append(
            QueryCase(
                id=item["id"],
                issue=item["issue"],
                style=item["style"],
                query=item["query"],
                expected_sections=tuple(item["expected_sections"]),
                expected_chunks=tuple(item["expected_chunks"]),
            )
        )
    ids = [case.id for case in cases]
    if len(set(ids)) != len(ids):
        raise ValueError("query ids must be unique")
    return cases


def is_relevant(case: QueryCase, chunk: RetrievedChunk) -> bool:
    """A chunk is relevant if its section or its own id is one the label expects."""
    return chunk.section_number in case.expected_sections or chunk.chunk_id in case.expected_chunks


def first_relevant_rank(case: QueryCase, chunks: Sequence[RetrievedChunk]) -> int | None:
    """1-based rank of the first relevant chunk, or None if there is none."""
    for position, chunk in enumerate(chunks, start=1):
        if is_relevant(case, chunk):
            return position
    return None


def evaluate(searcher: Searcher, cases: Sequence[QueryCase]) -> list[CaseResult]:
    """Run every case through the searcher and score it."""
    results: list[CaseResult] = []
    for case in cases:
        started = time.perf_counter()
        found = searcher.search(case.query, top_k=MAX_K)
        latency_ms = (time.perf_counter() - started) * 1000
        chunks = found.chunks
        results.append(
            CaseResult(
                case=case,
                rank=None if case.is_off_topic else first_relevant_rank(case, chunks),
                top_score=chunks[0].score if chunks else 0.0,
                top_citations=tuple(c.citation for c in chunks[:SHOWN_CITATIONS]),
                latency_ms=latency_ms,
            )
        )
    return results


def hit_rate(results: Sequence[CaseResult], k: int) -> tuple[int, int]:
    """(queries with a relevant result in the top k, in-scope queries)."""
    in_scope = [r for r in results if not r.case.is_off_topic]
    hits = sum(1 for r in in_scope if r.rank is not None and r.rank <= k)
    return hits, len(in_scope)


def mean_reciprocal_rank(results: Sequence[CaseResult]) -> float:
    """Average of 1/rank over in-scope queries (0 for a miss)."""
    in_scope = [r for r in results if not r.case.is_off_topic]
    if not in_scope:
        return 0.0
    return sum(1 / r.rank for r in in_scope if r.rank is not None) / len(in_scope)


def percentile(values: Sequence[float], fraction: float) -> float:
    """Nearest-rank percentile; 0.0 for no values."""
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, round(fraction * len(ordered)) - 1))
    return ordered[index]


def score_separation(results: Sequence[CaseResult]) -> dict[str, float | int]:
    """Compare top-1 scores of in-scope and off-topic queries.

    ``in_scope_above_best_off_topic`` counts in-scope queries whose top score
    beats the highest off-topic top score, i.e. how many a cut-off at that level
    would keep.
    """
    in_scope = [r.top_score for r in results if not r.case.is_off_topic]
    off_topic = [r.top_score for r in results if r.case.is_off_topic]
    best_off = max(off_topic) if off_topic else 0.0
    return {
        "in_scope_min": min(in_scope, default=0.0),
        "in_scope_median": statistics.median(in_scope) if in_scope else 0.0,
        "in_scope_max": max(in_scope, default=0.0),
        "off_topic_max": best_off,
        "off_topic_median": statistics.median(off_topic) if off_topic else 0.0,
        "in_scope_above_best_off_topic": sum(1 for s in in_scope if s > best_off),
        "in_scope_total": len(in_scope),
    }


def summarise(results: Sequence[CaseResult]) -> dict[str, Any]:
    """All the numbers in one JSON-friendly dictionary."""

    def block(subset: Sequence[CaseResult]) -> dict[str, Any]:
        return {
            "queries": len([r for r in subset if not r.case.is_off_topic]),
            "hits": {f"@{k}": hit_rate(subset, k)[0] for k in CUTOFFS},
            "mrr": round(mean_reciprocal_rank(subset), 3),
        }

    by_style = {s: block([r for r in results if r.case.style == s]) for s in STYLES}
    issues: dict[str, list[CaseResult]] = defaultdict(list)
    for result in results:
        if not result.case.is_off_topic:
            issues[result.case.issue].append(result)
    latencies = [r.latency_ms for r in results]
    return {
        "overall": block(results),
        "by_style": by_style,
        "by_issue": {issue: block(items) for issue, items in issues.items()},
        "score_separation": score_separation(results),
        "latency_ms": {
            "p50": round(statistics.median(latencies), 1) if latencies else 0.0,
            "p95": round(percentile(latencies, P95), 1),
            "max": round(max(latencies, default=0.0), 1),
        },
    }


def _hits_cell(hits: int, total: int) -> str:
    share = (100 * hits / total) if total else 0.0
    return f"{hits:>2}/{total:<2} {share:5.1f}%"


def format_report(results: Sequence[CaseResult], summary: dict[str, Any]) -> str:
    """A readable table plus the list of queries that missed at 5."""
    lines = ["RETRIEVAL EVALUATION", ""]
    header = "group".ljust(22) + "".join(f"hit@{k}".ljust(14) for k in CUTOFFS) + "MRR"
    lines.append(header)
    rows = [("ALL", summary["overall"])]
    rows += [(style, summary["by_style"][style]) for style in STYLES]
    for name, block in rows:
        cells = "".join(
            _hits_cell(block["hits"][f"@{k}"], block["queries"]).ljust(14) for k in CUTOFFS
        )
        lines.append(name.ljust(22) + cells + f"{block['mrr']:.3f}")
    lines += ["", "BY ISSUE (hit@5)"]
    for issue, block in summary["by_issue"].items():
        lines.append(f"  {issue.ljust(26)} {_hits_cell(block['hits']['@5'], block['queries'])}")
    sep = summary["score_separation"]
    lines += [
        "",
        "SCORES (top-1 cosine similarity)",
        f"  in-scope   min {sep['in_scope_min']:.3f}  median {sep['in_scope_median']:.3f}"
        f"  max {sep['in_scope_max']:.3f}",
        f"  off-topic  median {sep['off_topic_median']:.3f}  max {sep['off_topic_max']:.3f}",
        f"  in-scope queries scoring above the best off-topic query: "
        f"{sep['in_scope_above_best_off_topic']}/{sep['in_scope_total']}",
        "",
        "LATENCY per query (ms): "
        f"p50 {summary['latency_ms']['p50']}  p95 {summary['latency_ms']['p95']}  "
        f"max {summary['latency_ms']['max']}",
        "",
        "MISSED AT 5 (in-scope queries with no relevant result in the top 5)",
    ]
    misses = [r for r in results if not r.case.is_off_topic and (r.rank is None or r.rank > 5)]
    if not misses:
        lines.append("  none")
    for miss in misses:
        wanted = ", ".join([*miss.case.expected_sections, *miss.case.expected_chunks])
        rank = "not in top 10" if miss.rank is None else f"first relevant at rank {miss.rank}"
        lines.append(f"  [{miss.case.style}] {miss.case.id}: wanted {wanted}; {rank}")
        lines.append(f"      top 3: {', '.join(miss.top_citations)}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """Command line entry: score the retriever and print the report."""
    parser = argparse.ArgumentParser(description="Measure retrieval quality on the labelled set.")
    parser.add_argument("--queries", type=Path, default=QUERIES_PATH)
    parser.add_argument("--index-dir", type=Path, default=DEFAULT_INDEX_DIR)
    parser.add_argument("--out", type=Path, default=None, help="Also write results as JSON here.")
    args = parser.parse_args(argv)

    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(encoding="utf-8")
    try:
        cases = load_cases(args.queries)
        retriever = LegalRetriever.from_disk(args.index_dir)
        results = evaluate(retriever, cases)
    except (LegalIndexError, CorpusLoadError, ValueError, OSError, KeyError) as error:
        print(f"error: {error}")
        return 1
    summary = summarise(results)
    print(format_report(results, summary))
    if args.out is not None:
        payload = {
            "summary": summary,
            "cases": [
                {
                    "id": r.case.id,
                    "rank": r.rank,
                    "top_score": r.top_score,
                    "top_citations": list(r.top_citations),
                    "latency_ms": round(r.latency_ms, 1),
                }
                for r in results
            ],
        }
        args.out.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"\nresults written to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
