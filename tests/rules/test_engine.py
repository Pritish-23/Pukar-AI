"""Tests for the rules engine.

Uses the real legal configs in ``config/legal``. Each rule's own logic is tested
in its own file; these tests cover running and combining them.
"""

from datetime import date, datetime
from typing import Any

import pytest

from pukar.config_loader import LegalConfigError, StaleConfigError
from pukar.rules import engine
from pukar.rules.engine import RulesConfig, load_rules_config, run_rules
from pukar.schema.case import Case

REFERENCE = date(2026, 11, 21)

RULE_ORDER = (
    "completeness",
    "consistency",
    "limitation",
    "consumer_status",
    "pecuniary_jurisdiction",
    "territorial_jurisdiction",
    "complaint_fee",
    "warranty",
    "parallel_proceedings",
)

PLACE = {"district": "Thane", "state": "Maharashtra"}

# A case with nothing for any rule to question.
CLEAR: dict[str, Any] = {
    "complainant": {"name": "Test Person", "address": "1 Sample Road", **PLACE},
    "opposite_parties": [
        {"name": "Sample Stores", "role": "seller", "address": "2 Sample Market", **PLACE}
    ],
    "product_or_service": {"category": "appliance", "description": "air conditioner"},
    "purchase": {
        "date": "2025-03-15",
        "consideration_paid": "42000",
        "invoice_no": "INV-1",
        **PLACE,
    },
    "warranty": {"months": 24, "terms_available": True},
    "defect_or_deficiency": {
        "description": "not cooling",
        "first_noticed_date": "2025-04-01",
    },
    "prior_complaints": [{"date": "2025-04-05", "channel": "phone", "complaint_id": "C-1"}],
    "refusal_or_inaction": {"date": "2026-10-28", "description": "no replacement"},
    "relief_sought": [{"type": "REPLACEMENT"}],
    "context": {
        "purpose": "PERSONAL",
        "bought_for_resale": False,
        "used_for_livelihood": False,
        "other_proceedings": False,
        "documents_available": ["invoice", "warranty_card", "complaint_records"],
    },
}


@pytest.fixture(scope="module")
def config() -> RulesConfig:
    return load_rules_config()


def make_case(sections: dict[str, Any] | None = None, **meta: Any) -> Case:
    base_meta = {
        "case_id": "test-case",
        "language": "hinglish",
        "reference_date": REFERENCE,
        "created_at": datetime(2026, 11, 21, 10, 0),
    }
    return Case.model_validate({"meta": {**base_meta, **meta}, **(sections or {})})


def test_runs_every_rule_once_in_order(config: RulesConfig) -> None:
    report = run_rules(make_case(), config)
    assert tuple(result.rule for result in report.results) == RULE_ORDER


def test_clear_case_needs_no_review(config: RulesConfig) -> None:
    report = run_rules(make_case(CLEAR), config)
    assert report.review_reasons == ()
    assert report.needs_human_review is False
    assert report.follow_up_questions == ()


def test_empty_case_needs_review_and_asks_questions(config: RulesConfig) -> None:
    report = run_rules(make_case(), config)
    assert report.needs_human_review is True
    assert "limitation: NEEDS_REVIEW/MISSING_PURCHASE_DATE" in report.review_reasons
    questions = report.follow_up_questions
    assert questions
    assert len(questions) == len(set(questions))
    assert questions[0] == report.result_for("completeness").evidence["follow_up_question"]


def test_a_flagged_result_triggers_review(config: RulesConfig) -> None:
    context = {**CLEAR["context"], "other_proceedings": True}
    report = run_rules(make_case({**CLEAR, "context": context}), config)
    assert report.needs_human_review is True
    assert report.review_reasons == ("parallel_proceedings: FLAGGED/OTHER_PROCEEDINGS_PENDING",)


def test_earlier_review_marks_are_kept(config: RulesConfig) -> None:
    case = make_case(CLEAR, needs_human_review=True)
    assert run_rules(case, config).needs_human_review is True

    case = make_case(CLEAR, review_reasons=["extraction: low confidence"])
    report = run_rules(case, config)
    assert report.needs_human_review is True
    assert report.review_reasons == ("extraction: low confidence",)


def test_the_case_is_not_modified(config: RulesConfig) -> None:
    case = make_case()
    before = case.model_dump()
    run_rules(case, config)
    assert case.model_dump() == before


def test_actions_are_attached_by_result_key(config: RulesConfig) -> None:
    actions = {"OK/CONSISTENT": ["Keep your papers together."]}
    report = run_rules(make_case(CLEAR), config, actions)
    assert report.result_for("consistency").next_actions == ("Keep your papers together.",)
    assert report.result_for("warranty").next_actions == ()


def test_unknown_rule_name_raises(config: RulesConfig) -> None:
    with pytest.raises(KeyError):
        run_rules(make_case(), config).result_for("nope")


def test_a_failing_rule_is_not_swallowed(
    config: RulesConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(case: Case) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(engine, "check_warranty", broken)
    with pytest.raises(RuntimeError, match="boom"):
        run_rules(make_case(), config)


def test_stale_config_is_rejected() -> None:
    with pytest.raises(StaleConfigError):
        load_rules_config(as_of=date(2100, 1, 1))
    assert issubclass(StaleConfigError, LegalConfigError)