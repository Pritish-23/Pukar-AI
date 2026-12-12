"""Tests for the parallel-proceedings rule (build plan, section 3.3).

Cases are built in memory; expected results are typed here by hand.
"""

from datetime import date, datetime
from typing import Any

import pytest

from pukar.rules.consumer_status import FOLLOW_UP_QUESTION_KEY
from pukar.rules.parallel import (
    LEGAL_BASIS_NOTE,
    PARALLEL_RESULT_KEYS,
    QUESTION,
    check_parallel_proceedings,
)
from pukar.schema.case import Case

META: dict[str, Any] = {
    "case_id": "test-case",
    "language": "hinglish",
    "reference_date": date(2026, 11, 21),
    "created_at": datetime(2026, 11, 21, 10, 0),
}


def make_case(answer: Any) -> Case:
    return Case.model_validate({"meta": META, "context": {"other_proceedings": answer}})


# (answer, expected key, answer status, pending flag or None, is a question asked)
CASES = [
    pytest.param(True, "FLAGGED/OTHER_PROCEEDINGS_PENDING", "PROVIDED", True, False, id="yes"),
    pytest.param(False, "OK/NO_OTHER_PROCEEDINGS", "PROVIDED", False, False, id="no"),
    pytest.param(None, "NEEDS_REVIEW/PROCEEDINGS_NOT_ASKED", "MISSING", None, True, id="not-asked"),
    pytest.param(
        {"status": "UNCERTAIN"},
        "NEEDS_REVIEW/PROCEEDINGS_UNCLEAR",
        "UNCERTAIN",
        None,
        True,
        id="unclear",
    ),
    pytest.param(
        {"value": False, "status": "UNCERTAIN"},
        "NEEDS_REVIEW/PROCEEDINGS_UNCLEAR",
        "UNCERTAIN",
        None,
        True,
        id="unsure-no-is-not-a-no",
    ),
    pytest.param(
        {"value": True, "status": "UNCERTAIN"},
        "NEEDS_REVIEW/PROCEEDINGS_UNCLEAR",
        "UNCERTAIN",
        None,
        True,
        id="unsure-yes",
    ),
]


@pytest.mark.parametrize(("answer", "key", "status", "pending", "asks"), CASES)
def test_parallel_results(
    answer: Any, key: str, status: str, pending: bool | None, asks: bool
) -> None:
    result = check_parallel_proceedings(make_case(answer))
    assert result.rule == "parallel_proceedings"
    assert result.key == key
    assert result.key in PARALLEL_RESULT_KEYS
    assert result.evidence["answer_status"] == status
    assert result.evidence.get("other_proceedings_pending") == pending
    assert result.evidence.get(FOLLOW_UP_QUESTION_KEY) == (QUESTION if asks else None)
    assert result.message
    assert result.legal_basis == (LEGAL_BASIS_NOTE,)
    assert result.next_actions == ()


def test_the_cases_above_reach_every_result_key() -> None:
    assert {param.values[1] for param in CASES} == set(PARALLEL_RESULT_KEYS)
    assert len(PARALLEL_RESULT_KEYS) == len(set(PARALLEL_RESULT_KEYS))


def test_case_without_a_context_section_counts_as_not_asked() -> None:
    result = check_parallel_proceedings(Case.model_validate({"meta": META}))
    assert result.key == "NEEDS_REVIEW/PROCEEDINGS_NOT_ASKED"