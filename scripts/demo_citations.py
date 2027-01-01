"""Show the citation verifier rejecting a fake section and accepting a real one.

A small demo for screenshots. It runs two synthetic draft sentences through the
same ``verify_text`` the pipeline uses and prints one verdict per draft.

Run it from the repo root:   python scripts/demo_citations.py
Add ``--dense`` to also run the model-based support check (slower to start).

The drafts are invented examples. Pukar is a drafting aid, not legal advice.
"""

import argparse
import sys
from pathlib import Path
from typing import Final

from pukar.legal_rag.citations import SupportChecker, VerificationReport, verify_text
from pukar.legal_rag.index import DEFAULT_INDEX_DIR, LegalIndexError
from pukar.legal_rag.models import CorpusLoadError, LegalCorpus, load_corpus

DEMO_DRAFTS: Final = (
    (
        "Fake section",
        "The opposite party is liable to pay compensation under "
        "Section 187 of the Consumer Protection Act, 2019.",
    ),
    (
        "Real section",
        "The complaint is within the two-year limitation period under "
        "Section 69 of the Consumer Protection Act, 2019.",
    ),
)


def describe(report: VerificationReport) -> tuple[str, str]:
    """Reduce a report to a verdict line and the reason behind it."""
    if not report.checks:
        return "NO CITATION FOUND", "the verifier found no section citation to check"
    if report.invalid:
        check = report.invalid[0]
        return f"REJECTED ({check.status.value})", check.detail
    if report.unsupported:
        check = report.unsupported[0]
        return (
            "REJECTED (unsupported)",
            f"{check.citation.label} exists, but the claim around it does not look "
            "like it is about that section",
        )
    return "ACCEPTED", report.checks[0].detail


def build_dense_checker(corpus: LegalCorpus, index_dir: Path) -> SupportChecker:
    """Load the model-based support check, as the evaluation script does."""
    from pukar.legal_rag.retrieve import LegalRetriever
    from pukar.legal_rag.support import DenseRanker, TopKSupportChecker

    retriever = LegalRetriever.from_disk(index_dir, corpus=corpus)
    return TopKSupportChecker(DenseRanker(retriever))


def main(argv: list[str] | None = None) -> int:
    """Command line entry: verify the demo drafts and print the verdicts."""
    parser = argparse.ArgumentParser(description="Citation verifier demo.")
    parser.add_argument("--dense", action="store_true", help="Also run the dense support check.")
    parser.add_argument("--index-dir", type=Path, default=DEFAULT_INDEX_DIR)
    args = parser.parse_args(argv)

    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(encoding="utf-8")
    try:
        corpus = load_corpus()
        checker = build_dense_checker(corpus, args.index_dir) if args.dense else None
    except (CorpusLoadError, LegalIndexError, OSError) as error:
        print(f"error: {error}")
        return 1

    mode = "structural + dense support check" if args.dense else "structural checks"
    print(f"PUKAR CITATION VERIFIER DEMO ({mode}, synthetic drafts)")
    for number, (label, text) in enumerate(DEMO_DRAFTS, start=1):
        verdict, reason = describe(verify_text(text, corpus, support_checker=checker))
        print(f"\n{number}. {label}")
        print(f"   Draft:  {text}")
        print(f"   Result: {verdict}")
        print(f"   Why:    {reason}")
    print("\nPukar is a drafting aid, not legal advice.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())