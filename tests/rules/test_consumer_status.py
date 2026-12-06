"""Tests for the consumer-status rule (build plan, section 3.3).

Unit tests use the real ``consumer_status.yaml`` (a local file) and in-memory
cases; they never touch the network or a model. The rule must never decide the
law: it only returns OK (clearly personal) or NEEDS_REVIEW.
"""

from datetime import datetime
from itertools import product
from typing import Any

import pytest

from pukar.config_loader import ConsumerStatusConfig, load_consumer_status
from pukar.rules.consumer_status import (
    CONSUMER_STATUS_RESULT_KEYS,
    FOLLOW_UP_QUESTION_KEY,
    check_consumer_status,
)
from pukar.schema.case import Case, Tracked
from pukar.schema.common import Purpose, Status


@pytest.fixture(scope="module")
def config() -> ConsumerStatusConfig:
    return load_consumer_status()


def make_case(**context: Any) -> Case:
    """Build a minimal Case. Omitted or ``None`` answers are MISSING."""
    return Case.model_validate(
        {
            "meta": {
                "case_id": "test-case",
                "language": "hinglish",
                "reference_date": "2026-11-21",
                "created_at": datetime(2026, 11, 21, 10, 0),
            },
            "context": context,
        }
    )


# Expected results are typed here on purpose: an independent check on the rule.
CASES = [
    pytest.param({"purpose": Purpose.PERSONAL}, Status.OK, "PERSONAL_PURPOSE", id="personal"),
    pytest.param(
        {"purpose": Purpose.PERSONAL, "bought_for_resale": False, "used_for_livelihood": False},
        Status.OK,
        "PERSONAL_PURPOSE",
        id="personal-flags-false",
    ),
    pytest.param(
        {"purpose": Purpose.COMMERCIAL},
        Status.NEEDS_REVIEW,
        "COMMERCIAL_PURPOSE",
        id="commercial",
    ),
    pytest.param(
        {"bought_for_resale": True},
        Status.NEEDS_REVIEW,
        "COMMERCIAL_PURPOSE",
        id="resale-flag-only",
    ),
    pytest.param(
        {"purpose": Purpose.COMMERCIAL, "used_for_livelihood": True},
        Status.NEEDS_REVIEW,
        "COMMERCIAL_WITH_LIVELIHOOD_CLAIM",
        id="commercial-with-livelihood",
    ),
    pytest.param(
        {"purpose": Purpose.LIVELIHOOD},
        Status.NEEDS_REVIEW,
        "LIVELIHOOD_USE",
        id="livelihood-purpose",
    ),
    pytest.param(
        {"used_for_livelihood": True},
        Status.NEEDS_REVIEW,
        "LIVELIHOOD_USE",
        id="livelihood-flag-only",
    ),
    pytest.param(
        {"purpose": Purpose.PERSONAL, "bought_for_resale": True},
        Status.NEEDS_REVIEW,
        "CONFLICTING_PURPOSE_ANSWERS",
        id="personal-with-resale",
    ),
    pytest.param(
        {"purpose": Purpose.PERSONAL, "used_for_livelihood": True},
        Status.NEEDS_REVIEW,
        "CONFLICTING_PURPOSE_ANSWERS",
        id="personal-with-livelihood",
    ),
    pytest.param({}, Status.NEEDS_REVIEW, "PURPOSE_UNCLEAR", id="nothing-answered"),
    pytest.param(
        {"purpose": Purpose.UNKNOWN},
        Status.NEEDS_REVIEW,
        "PURPOSE_UNCLEAR",
        id="purpose-unknown",
    ),
    pytest.param(
        {"purpose": Purpose.UNKNOWN, "bought_for_resale": False, "used_for_livelihood": False},
        Status.NEEDS_REVIEW,
        "PURPOSE_UNCLEAR",
        id="purpose-unknown-flags-false",
    ),
]


@pytest.mark.parametrize(("context", "status", "reason"), CASES)
def test_expected_results(
    config: ConsumerStatusConfig, context: dict[str, Any], status: Status, reason: str
) -> None:
    result = check_consumer_status(make_case(**context), config)
    assert result.status is status
    assert result.reason_code == reason


@pytest.mark.parametrize(("context", "status", "reason"), CASES)
def test_every_result_has_required_parts(
    config: ConsumerStatusConfig, context: dict[str, Any], status: Status, reason: str
) -> None:
    result = check_consumer_status(make_case(**context), config)
    assert result.rule == "consumer_status"
    assert result.key in CONSUMER_STATUS_RESULT_KEYS
    assert result.message
    assert result.legal_basis == config.legal_basis
    assert result.next_actions == ()


@pytest.mark.parametrize(("context", "status", "reason"), CASES)
def test_follow_up_question_only_when_review_is_needed(
    config: ConsumerStatusConfig, context: dict[str, Any], status: Status, reason: str
) -> None:
    result = check_consumer_status(make_case(**context), config)
    if status is Status.NEEDS_REVIEW:
        question = result.evidence[FOLLOW_UP_QUESTION_KEY]
        assert isinstance(question, str)
        assert question.endswith("?")
    else:
        assert FOLLOW_UP_QUESTION_KEY not in result.evidence


def test_result_keys_cover_all_six_outcomes() -> None:
    assert len(CONSUMER_STATUS_RESULT_KEYS) == 6
    assert len(set(CONSUMER_STATUS_RESULT_KEYS)) == 6
    reasons = {reason for _, _, reason in (param.values for param in CASES)}
    assert {key.split("/")[1] for key in CONSUMER_STATUS_RESULT_KEYS} == reasons


def test_evidence_records_only_provided_answers(config: ConsumerStatusConfig) -> None:
    result = check_consumer_status(
        make_case(purpose=Purpose.PERSONAL, bought_for_resale=False), config
    )
    assert result.evidence["purpose_status"] == "PROVIDED"
    assert result.evidence["purpose"] == "PERSONAL"
    assert result.evidence["bought_for_resale"] is False  # "no" is an answer
    assert "used_for_livelihood" not in result.evidence  # never answered


def test_missing_answers_leave_no_value_in_evidence(config: ConsumerStatusConfig) -> None:
    result = check_consumer_status(make_case(), config)
    assert result.evidence["purpose_status"] == "MISSING"
    assert "purpose" not in result.evidence
    assert "bought_for_resale" not in result.evidence
    assert "used_for_livelihood" not in result.evidence


def test_uncertain_purpose_is_not_used(config: ConsumerStatusConfig) -> None:
    case = make_case()
    case.context.purpose = Tracked.uncertain(Purpose.PERSONAL)
    result = check_consumer_status(case, config)
    assert result.reason_code == "PURPOSE_UNCLEAR"
    assert result.evidence["purpose_status"] == "UNCERTAIN"
    assert "purpose" not in result.evidence


def test_uncertain_flag_is_not_used(config: ConsumerStatusConfig) -> None:
    case = make_case(purpose=Purpose.PERSONAL)
    case.context.bought_for_resale = Tracked.uncertain(True)
    result = check_consumer_status(case, config)
    assert result.status is Status.OK
    assert "bought_for_resale" not in result.evidence


def test_commercial_and_livelihood_messages_refer_to_a_professional(
    config: ConsumerStatusConfig,
) -> None:
    for context in (
        {"purpose": Purpose.COMMERCIAL},
        {"purpose": Purpose.LIVELIHOOD},
        {"purpose": Purpose.COMMERCIAL, "used_for_livelihood": True},
    ):
        result = check_consumer_status(make_case(**context), config)
        assert "professional" in result.message


def test_messages_make_no_verdict_or_prediction(config: ConsumerStatusConfig) -> None:
    forbidden = (
        "you are not a consumer",
        "you are a consumer",
        "not eligible",
        "you are eligible",
        "will win",
        "will succeed",
        "your complaint will",
    )
    for param in CASES:
        context = param.values[0]
        result = check_consumer_status(make_case(**context), config)
        text = f"{result.message} {result.evidence.get(FOLLOW_UP_QUESTION_KEY, '')}".lower()
        for phrase in forbidden:
            assert phrase not in text


def test_the_rule_never_decides_the_law(config: ConsumerStatusConfig) -> None:
    """Over every input combination: OK only for clearly personal use, never a verdict."""
    purposes: list[Purpose | None] = [None, *Purpose]
    flags: list[bool | None] = [None, True, False]
    for purpose, resale, livelihood in product(purposes, flags, flags):
        result = check_consumer_status(
            make_case(purpose=purpose, bought_for_resale=resale, used_for_livelihood=livelihood),
            config,
        )
        clearly_personal = (
            purpose is Purpose.PERSONAL and resale is not True and livelihood is not True
        )
        assert result.status in {Status.OK, Status.NEEDS_REVIEW}
        assert (result.status is Status.OK) == clearly_personal
        assert result.key in CONSUMER_STATUS_RESULT_KEYS
        if result.status is Status.NEEDS_REVIEW:
            assert FOLLOW_UP_QUESTION_KEY in result.evidence


def test_reasons_over_every_input_combination(config: ConsumerStatusConfig) -> None:
    """Reason codes agree with an independently written oracle for all 45 combinations."""
    purposes: list[Purpose | None] = [None, *Purpose]
    flags: list[bool | None] = [None, True, False]
    for purpose, resale, livelihood in product(purposes, flags, flags):
        result = check_consumer_status(
            make_case(purpose=purpose, bought_for_resale=resale, used_for_livelihood=livelihood),
            config,
        )
        says_commercial = purpose is Purpose.COMMERCIAL or resale is True
        says_livelihood = purpose is Purpose.LIVELIHOOD or livelihood is True
        if purpose is Purpose.PERSONAL and (resale is True or livelihood is True):
            expected = "CONFLICTING_PURPOSE_ANSWERS"
        elif says_commercial and says_livelihood:
            expected = "COMMERCIAL_WITH_LIVELIHOOD_CLAIM"
        elif says_commercial:
            expected = "COMMERCIAL_PURPOSE"
        elif says_livelihood:
            expected = "LIVELIHOOD_USE"
        elif purpose is Purpose.PERSONAL:
            expected = "PERSONAL_PURPOSE"
        else:
            expected = "PURPOSE_UNCLEAR"
        assert result.reason_code == expected, (purpose, resale, livelihood)
