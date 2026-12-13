"""Run the rules engine on case JSON files and print a readable report.

Usage:
    python scripts/run_rules.py                      # every file in data/samples
    python scripts/run_rules.py path/to/case.json    # only the files given
"""

import argparse
import sys
import textwrap
from pathlib import Path
from typing import Final

import yaml

from pukar.rules.engine import RulesConfig, RulesReport, load_rules_config, run_rules
from pukar.schema.case import Case

ROOT: Final = Path(__file__).resolve().parents[1]
SAMPLES_DIR: Final = ROOT / "data" / "samples"
ACTIONS_PATH: Final = ROOT / "config" / "templates" / "actions.yaml"

WIDTH: Final = 88
DISCLAIMER: Final = (
    "Pukar is an automated drafting aid, not legal advice. Please have the document "
    "reviewed by a qualified professional before relying on it."
)


def _wrap(text: str, first: str = "    ", rest: str = "    ") -> str:
    return textwrap.fill(text, width=WIDTH, initial_indent=first, subsequent_indent=rest)


def format_report(case: Case, report: RulesReport) -> str:
    """Turn one report into plain text."""
    lines = [
        "=" * WIDTH,
        f"Case: {case.meta.case_id}   Report date: {case.meta.reference_date:%d %B %Y}",
        f"Needs human review: {'YES' if report.needs_human_review else 'no'}",
        "=" * WIDTH,
    ]
    for result in report.results:
        lines += ["", f"[{result.status.value}] {result.rule}  ({result.reason_code})"]
        lines.append(_wrap(result.message))
        if result.next_actions:
            lines.append("    What you can do:")
            lines += [_wrap(action, "      - ", "        ") for action in result.next_actions]

    if report.follow_up_questions:
        lines += ["", "Questions we still need to ask:"]
        lines += [_wrap(question, "  - ", "    ") for question in report.follow_up_questions]

    lines += ["", _wrap(DISCLAIMER, "", ""), ""]
    return "\n".join(lines)


def run_file(path: Path, config: RulesConfig, actions: dict[str, list[str]]) -> str:
    """Load one case file and return its report."""
    case = Case.model_validate_json(path.read_text(encoding="utf-8"))
    return format_report(case, run_rules(case, config, actions))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print the rules report for case files.")
    parser.add_argument("files", nargs="*", type=Path, help="case JSON files")
    args = parser.parse_args(argv)

    paths = args.files or sorted(SAMPLES_DIR.glob("*.json"))
    if not paths:
        print(f"No case files found in {SAMPLES_DIR}", file=sys.stderr)
        return 1

    config = load_rules_config()
    actions = yaml.safe_load(ACTIONS_PATH.read_text(encoding="utf-8"))["actions"]
    for path in paths:
        if not path.is_file():
            print(f"File not found: {path}", file=sys.stderr)
            return 1
        print(run_file(path, config, actions))
    return 0


if __name__ == "__main__":
    sys.exit(main())