"""Measure how well the citation verifier rejects bad drafts and passes good ones.

Reads ``eval/citation_drafts.json`` (one citation per draft, each with a known
category) and runs every draft three ways: structural checks only, structural
plus the BM25 support check, and structural plus the dense support check.

A draft is *rejected* when the verifier reports an invalid or unsupported
citation. A draft in which no citation is found is therefore *accepted*, exactly
as the pipeline would accept it, and is listed separately.

* rejection rate: share of bad drafts rejected (higher is better);
* false-reject rate: share of valid drafts rejected (lower is better).

Run it from the repo root:   python eval/run_citation_eval.py
The drafts were written by the verifier's author and have not been reviewed by a
lawyer, so the rates are likely optimistic compared with real model output.
"""

import argparse
import json
import math
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Final

from pukar.legal_rag.citations import CitationStatus, SupportChecker, verify_text
from pukar.legal_rag.index import DEFAULT_INDEX_DIR, LegalIndexError
from pukar.legal_rag.models import CorpusLoadError, LegalCorpus, load_corpus
from pukar.legal_rag.retrieve import LegalRetriever
from pukar.legal_rag.support import (
    DEFAULT_TOP_SECTIONS,
    Bm25Ranker,
    DenseRanker,
    Ranker,
    TopKSupportChecker,
)

DRAFTS_PATH: Final = Path("eval/citation_drafts.json")
VALID: Final = "valid"
WRONG_CLAIM: Final = "wrong_claim"
UNSUPPORTED: Final = "unsupported"
NOT_FOUND: Final = "not_extracted"
EXPECTED_REASON: Final = {
    "unknown_section": CitationStatus.UNKNOWN_SECTION.value,
    "wrong_subsection": CitationStatus.WRONG_SUBSECTION.value,
    WRONG_CLAIM: UNSUPPORTED,
    "other_statute": CitationStatus.OTHER_STATUTE.value,
}
CATEGORIES: Final = (VALID, *EXPECTED_REASON)
STYLES: Final = ("english", "hinglish", "hindi")
SENSITIVITY_TOPS: Final = (3, 10)
Z_95: Final = 1.96
REQUIRED_KEYS: Final = {"id", "category", "style", "section", "text"}


@dataclass(frozen=True)
class Draft:
    """One labelled draft sentence."""

    id: str
    category: str
    style: str
    section: str
    text: str


@dataclass(frozen=True)
class Outcome:
    """What the verifier did with one draft."""

    id: str
    category: str
    style: str
    rejected: bool
    reason: str
    abstained: bool

    @property
    def right_reason(self) -> bool:
        """A bad draft rejected for the fault it was built to contain."""
        return self.rejected and self.reason == EXPECTED_REASON.get(self.category)


def load_drafts(path: Path) -> list[Draft]:
    """Read and validate the labelled drafts."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    drafts: list[Draft] = []
    for item in raw["drafts"]:
        missing = REQUIRED_KEYS - item.keys()
        if missing:
            raise ValueError(f"draft {item.get('id', '?')!r} is missing {sorted(missing)}")
        if item["category"] not in CATEGORIES:
            raise ValueError(f"draft {item['id']!r} has unknown category {item['category']!r}")
        if item["style"] not in STYLES:
            raise ValueError(f"draft {item['id']!r} has unknown style {item['style']!r}")
        drafts.append(Draft(**{key: item[key] for key in REQUIRED_KEYS}))
    if len({draft.id for draft in drafts}) != len(drafts):
        raise ValueError("draft ids must be unique")
    return drafts


def judge(draft: Draft, corpus: LegalCorpus, checker: SupportChecker | None) -> Outcome:
    """Verify one draft and reduce the report to accept or reject."""
    report = verify_text(draft.text, corpus, support_checker=checker)
    abstained = any(c.support and "abstained" in c.support.method for c in report.checks)
    if not report.checks:
        reason, rejected = NOT_FOUND, False
    elif report.invalid:
        reason, rejected = report.invalid[0].status.value, True
    elif report.unsupported:
        reason, rejected = UNSUPPORTED, True
    else:
        reason, rejected = CitationStatus.VALID.value, False
    return Outcome(draft.id, draft.category, draft.style, rejected, reason, abstained)


def evaluate(
    drafts: Sequence[Draft], corpus: LegalCorpus, checker: SupportChecker | None
) -> list[Outcome]:
    """Judge every draft with one configuration."""
    return [judge(draft, corpus, checker) for draft in drafts]


def wilson(hits: int, total: int) -> tuple[float, float]:
    """95% Wilson interval for a share; shows how uncertain a small sample is."""
    if total == 0:
        return 0.0, 0.0
    share = hits / total
    scale = 1 + Z_95**2 / total
    centre = (share + Z_95**2 / (2 * total)) / scale
    half = Z_95 * math.sqrt(share * (1 - share) / total + Z_95**2 / (4 * total**2)) / scale
    return max(0.0, centre - half), min(1.0, centre + half)


def _count(outcomes: Sequence[Outcome]) -> dict[str, Any]:
    hits = sum(o.rejected for o in outcomes)
    low, high = wilson(hits, len(outcomes))
    return {
        "rejected": hits,
        "total": len(outcomes),
        "rate": round(hits / len(outcomes), 3) if outcomes else 0.0,
        "ci95": [round(low, 3), round(high, 3)],
    }


def summarise(outcomes: Sequence[Outcome]) -> dict[str, Any]:
    """Headline rates plus breakdowns for one configuration."""
    bad = [o for o in outcomes if o.category != VALID]
    good = [o for o in outcomes if o.category == VALID]
    return {
        "rejection": _count(bad),
        "false_reject": _count(good),
        "right_reason": sum(o.right_reason for o in bad),
        "by_category": {c: _count([o for o in outcomes if o.category == c]) for c in CATEGORIES},
        "false_reject_by_style": {s: _count([o for o in good if o.style == s]) for s in STYLES},
        "not_extracted": [o.id for o in outcomes if o.reason == NOT_FOUND],
        "abstained": sum(o.abstained for o in outcomes),
    }


def _cell(block: dict[str, Any]) -> str:
    return f"{block['rejected']:>2}/{block['total']:<2} {100 * block['rate']:5.1f}%"


def _interval(block: dict[str, Any]) -> str:
    low, high = block["ci95"]
    return f"{100 * low:.0f}-{100 * high:.0f}%"


def format_report(runs: dict[str, list[Outcome]]) -> str:
    """Side-by-side table of all configurations, then the individual mistakes."""
    summaries = {name: summarise(outcomes) for name, outcomes in runs.items()}
    width = 24
    lines = ["CITATION VERIFIER EVALUATION", ""]
    lines.append("measure".ljust(28) + "".join(name.ljust(width) for name in runs))
    for label, key in (
        ("rejection rate (bad)", "rejection"),
        ("false-reject (valid)", "false_reject"),
    ):
        lines.append(
            label.ljust(28) + "".join(_cell(s[key]).ljust(width) for s in summaries.values())
        )
    for label, key in (
        ("  95% range, rejection", "rejection"),
        ("  95% range, false-rej", "false_reject"),
    ):
        cells = "".join(_interval(s[key]).ljust(width) for s in summaries.values())
        lines.append(label.ljust(28) + cells)
    lines += ["", "REJECTED BY CATEGORY"]
    for category in CATEGORIES:
        cells = "".join(_cell(s["by_category"][category]).ljust(width) for s in summaries.values())
        lines.append(f"  {category}".ljust(28) + cells)
    lines += ["", "FALSE REJECTS BY STYLE"]
    for style in STYLES:
        cells = "".join(
            _cell(s["false_reject_by_style"][style]).ljust(width) for s in summaries.values()
        )
        lines.append(f"  {style}".ljust(28) + cells)
    for name, summary in summaries.items():
        lines += ["", f"MISTAKES: {name}"]
        lines.append(f"  abstentions: {summary['abstained']}")
        lines.append(f"  no citation found: {', '.join(summary['not_extracted']) or 'none'}")
        false_rejects = [
            f"{o.id} ({o.reason})" for o in runs[name] if o.category == VALID and o.rejected
        ]
        lines.append(f"  valid but rejected: {', '.join(false_rejects) or 'none'}")
        passed = [o.id for o in runs[name] if o.category != VALID and not o.rejected]
        lines.append(f"  bad but accepted: {', '.join(passed) or 'none'}")
        odd = [
            f"{o.id} ({o.reason})"
            for o in runs[name]
            if o.category != VALID and o.rejected and not o.right_reason
        ]
        lines.append(f"  rejected for another reason: {', '.join(odd) or 'none'}")
    return "\n".join(lines)


def run_all(
    drafts: Sequence[Draft], corpus: LegalCorpus, rankers: Sequence[Ranker]
) -> tuple[dict[str, list[Outcome]], dict[str, dict[str, Any]]]:
    """Headline runs at the default cut-off, plus a sensitivity table at other cut-offs."""
    runs = {"structural": evaluate(drafts, corpus, None)}
    sensitivity: dict[str, dict[str, Any]] = {}
    for ranker in rankers:
        runs[f"+{ranker.name}"] = evaluate(drafts, corpus, TopKSupportChecker(ranker))
        for top in SENSITIVITY_TOPS:
            checker = TopKSupportChecker(ranker, top_sections=top)
            sensitivity[f"{ranker.name} top-{top}"] = summarise(evaluate(drafts, corpus, checker))
    return runs, sensitivity


def main(argv: list[str] | None = None) -> int:
    """Command line entry: score the verifier and print the report."""
    parser = argparse.ArgumentParser(description="Measure the citation verifier.")
    parser.add_argument("--drafts", type=Path, default=DRAFTS_PATH)
    parser.add_argument("--index-dir", type=Path, default=DEFAULT_INDEX_DIR)
    parser.add_argument("--no-dense", action="store_true", help="Skip the model-based ranker.")
    parser.add_argument("--out", type=Path, default=None, help="Also write results as JSON here.")
    args = parser.parse_args(argv)

    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(encoding="utf-8")
    try:
        drafts = load_drafts(args.drafts)
        corpus = load_corpus()
        rankers: list[Ranker] = [Bm25Ranker(corpus)]
        if not args.no_dense:
            retriever = LegalRetriever.from_disk(args.index_dir, corpus=corpus)
            rankers.append(DenseRanker(retriever))
        runs, sensitivity = run_all(drafts, corpus, rankers)
    except (LegalIndexError, CorpusLoadError, ValueError, OSError, KeyError) as error:
        print(f"error: {error}")
        return 1
    print(format_report(runs))
    print(f"\nSENSITIVITY (headline cut-off is top-{DEFAULT_TOP_SECTIONS}; do not tune on this)")
    for name, summary in sensitivity.items():
        print(
            f"  {name.ljust(16)} rejection {_cell(summary['rejection'])}"
            f"   false-reject {_cell(summary['false_reject'])}"
        )
    if args.out is not None:
        payload = {
            "summary": {name: summarise(outcomes) for name, outcomes in runs.items()},
            "sensitivity": sensitivity,
            "outcomes": {name: [asdict(o) for o in outcomes] for name, outcomes in runs.items()},
        }
        args.out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        print(f"\nresults written to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
