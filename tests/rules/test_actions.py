"""Tests for ``config/templates/actions.yaml``.

A new reason code without action text must fail here (build plan, section 3.1).
"""

from datetime import date, datetime
from pathlib import Path
from typing import Any, Final

import pytest
import yaml

from pukar.rules.completeness import COMPLETENESS_RESULT_KEYS
from pukar.rules.consistency import CONSISTENCY_RESULT_KEYS
from pukar.rules.consumer_status import CONSUMER_STATUS_RESULT_KEYS
from pukar.rules.engine import load_rules_config, run_rules
from pukar.rules.fees import FEE_RESULT_KEYS
from pukar.rules.jurisdiction import TIER_RESULT_KEYS
from pukar.rules.limitation import LIMITATION_RESULT_KEYS
from pukar.rules.parallel import PARALLEL_RESULT_KEYS
from pukar.rules.territorial import TERRITORIAL_RESULT_KEYS
from pukar.rules.warranty import WARRANTY_RESULT_KEYS
from pukar.schema.case import Case

ACTIONS_PATH: Final = Path(__file__).resolve().parents[2] / "config" / "templates" / "actions.yaml"

ALL_RESULT_KEYS: Final = frozenset(
    COMPLETENESS_RESULT_KEYS
    + CONSISTENCY_RESULT_KEYS
    + CONSUMER_STATUS_RESULT_KEYS
    + FEE_RESULT_KEYS
    + TIER_RESULT_KEYS
    + LIMITATION_RESULT_KEYS
    + PARALLEL_RESULT_KEYS
    + TERRITORIAL_RESULT_KEYS
    + WARRANTY_RESULT_KEYS
)

PROFESSIONAL_PREFIX: Final = "Ask a professional: "
STATUSES_NEEDING_A_QUESTION: Final = ("NEEDS_REVIEW", "FLAGGED", "LIKELY_BARRED")

# Wording that would predict an outcome. A safety net, not a substitute for review.
BANNED_PHRASES: Final = ("you will win", "guarantee", "strong case", "weak case", "will succeed")


@pytest.fixture(scope="module")
def document() -> dict[str, Any]:
    loaded = yaml.safe_load(ACTIONS_PATH.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


@pytest.fixture(scope="module")
def actions(document: dict[str, Any]) -> dict[str, list[str]]:
    result: dict[str, list[str]] = document["actions"]
    return result


def test_metadata_is_present(document: dict[str, Any]) -> None:
    assert document["version"]
    assert isinstance(document["verified_on"], date)
    assert document["source_url"].startswith("https://")


def test_every_result_key_has_actions(actions: dict[str, list[str]]) -> None:
    assert ALL_RESULT_KEYS - set(actions) == set()


def test_there_are_no_unused_keys(actions: dict[str, list[str]]) -> None:
    assert set(actions) - ALL_RESULT_KEYS == set()


def test_every_entry_is_a_list_of_text(actions: dict[str, list[str]]) -> None:
    for key, lines in actions.items():
        assert isinstance(lines, list) and lines, key
        assert all(isinstance(line, str) and line.strip() for line in lines), key


def test_unclear_results_have_a_professional_question(actions: dict[str, list[str]]) -> None:
    for key, lines in actions.items():
        if key.split("/")[0] in STATUSES_NEEDING_A_QUESTION:
            assert any(line.startswith(PROFESSIONAL_PREFIX) for line in lines), key


def test_no_outcome_predictions(actions: dict[str, list[str]]) -> None:
    for key, lines in actions.items():
        text = " ".join(lines).lower()
        assert not [phrase for phrase in BANNED_PHRASES if phrase in text], key


def test_engine_attaches_actions_to_every_result(actions: dict[str, list[str]]) -> None:
    case = Case.model_validate(
        {
            "meta": {
                "case_id": "test-case",
                "language": "en",
                "reference_date": date(2026, 11, 21),
                "created_at": datetime(2026, 11, 21, 10, 0),
            }
        }
    )
    report = run_rules(case, load_rules_config(), actions)
    assert all(result.next_actions for result in report.results)