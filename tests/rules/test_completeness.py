"""Tests for the completeness rule (build plan, section 3.3).

Unit tests use in-memory cases only; the rule needs no config and the tests never
touch the network or a model. Expected results are typed into this file on
purpose, as an independent check on the rule. Property tests use Hypothesis and
an independently written oracle.
"""

import copy
from datetime import datetime
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from pukar.rules.completeness import (
    COMPLETENESS_RESULT_KEYS,
    DOCUMENT_COMPLAINT_RECORDS,
    DOCUMENT_INVOICE,
    DOCUMENT_WARRANTY_CARD,
    LEGAL_BASIS_NOTE,
    MissingField,
    _join,
    check_completeness,
    check_documents,
    expected_documents,
    find_missing_fields,
)
from pukar.rules.consumer_status import FOLLOW_UP_QUESTION_KEY
from pukar.rules.types import RuleResult
from pukar.schema.case import Case
from pukar.schema.common import FieldStatus, Status

META: dict[str, Any] = {
    "case_id": "test-case",
    "language": "hinglish",
    "reference_date": "2026-11-21",
    "created_at": datetime(2026, 11, 21, 10, 0),
}

# A complete case: every mandatory detail and every expected document is present.
FULL: dict[str, Any] = {
    "complainant": {"name": "Ramesh", "address": "Thane", "district": "Thane"},
    "opposite_parties": [{"name": "Acme", "address": "Mumbai"}],
    "product_or_service": {"description": "split AC"},
    "purchase": {"date": "2025-03-15", "consideration_paid": "42000"},
    "defect_or_deficiency": {"description": "not cooling", "first_noticed_date": "2025-04-01"},
    "relief_sought": [{"type": "REPLACEMENT"}],
    "warranty": {"months": 12},
    "prior_complaints": [{"date": "2025-05-01"}],
    "context": {"documents_available": ["invoice", "Warranty Card", "complaint-records"]},
}


def uncertain(value: Any) -> dict[str, Any]:
    """Full-form Tracked input for an UNCERTAIN field."""
    return {"value": value, "status": "UNCERTAIN"}


def make_case(**changes: Any) -> Case:
    """Build a Case from FULL with whole sections overridden."""
    data = copy.deepcopy(FULL)
    data.update(changes)
    return Case.model_validate({"meta": META, **data})


def empty_case() -> Case:
    """A Case with nothing but the meta block."""
    return Case.model_validate({"meta": META})


def read_fields(result: RuleResult) -> list[tuple[str, str]]:
    """Read (path, status) of each missing field from the flat evidence."""
    count = result.evidence["missing_field_count"]
    assert isinstance(count, int)
    return [
        (
            str(result.evidence[f"missing_field_{i}"]),
            str(result.evidence[f"missing_field_{i}_status"]),
        )
        for i in range(1, count + 1)
    ]


def read_missing_documents(result: RuleResult) -> list[str] | None:
    """Read missing document keys; None when the documents question was never asked."""
    if not result.evidence["documents_asked"]:
        return None
    count = result.evidence["missing_document_count"]
    assert isinstance(count, int)
    return [str(result.evidence[f"missing_document_{i}"]) for i in range(1, count + 1)]


# (changes, status, reason, missing fields as (path, status), missing documents or None)
CASES = [
    pytest.param({}, Status.OK, "COMPLETE", [], [], id="complete"),
    pytest.param(
        {"context": {}},
        Status.NEEDS_REVIEW,
        "DOCUMENTS_NOT_ASKED",
        [],
        None,
        id="documents-not-asked",
    ),
    pytest.param(
        {"context": {"documents_available": ["invoice"]}},
        Status.FLAGGED,
        "MISSING_DOCUMENTS",
        [],
        ["warranty_card", "complaint_records"],
        id="two-documents-missing",
    ),
    pytest.param(
        {"context": {"documents_available": []}},
        Status.FLAGGED,
        "MISSING_DOCUMENTS",
        [],
        ["invoice", "warranty_card", "complaint_records"],
        id="documents-list-empty-means-none",
    ),
    pytest.param(
        {
            "warranty": {"months": 0},
            "prior_complaints": [],
            "context": {"documents_available": ["Invoice"]},
        },
        Status.OK,
        "COMPLETE",
        [],
        [],
        id="only-the-invoice-is-expected",
    ),
    pytest.param(
        {"context": {"documents_available": ["INVOICE", " warranty card ", "Complaint-Records"]}},
        Status.OK,
        "COMPLETE",
        [],
        [],
        id="document-names-are-normalised",
    ),
    pytest.param(
        {
            "context": {
                "documents_available": ["invoice", "warranty_card", "complaint_records", "photos"]
            }
        },
        Status.OK,
        "COMPLETE",
        [],
        [],
        id="unknown-documents-are-ignored",
    ),
    pytest.param(
        {"opposite_parties": [{"name": "Acme", "address": "Mumbai"}, {"name": "Beta"}]},
        Status.NEEDS_REVIEW,
        "MISSING_MANDATORY_FIELDS",
        [("opposite_parties[2].address", "MISSING")],
        [],
        id="second-party-has-no-address",
    ),
    pytest.param(
        {"opposite_parties": [{"address": "Mumbai"}]},
        Status.NEEDS_REVIEW,
        "MISSING_MANDATORY_FIELDS",
        [("opposite_parties[1].name", "MISSING")],
        [],
        id="single-party-has-no-name",
    ),
    pytest.param(
        {"opposite_parties": []},
        Status.NEEDS_REVIEW,
        "MISSING_MANDATORY_FIELDS",
        [("opposite_parties", "MISSING")],
        [],
        id="no-opposite-party",
    ),
    pytest.param(
        {"complainant": {"name": "Ramesh", "address": "Thane", "district": uncertain("Thane")}},
        Status.NEEDS_REVIEW,
        "MISSING_MANDATORY_FIELDS",
        [("complainant.district", "UNCERTAIN")],
        [],
        id="district-is-uncertain",
    ),
    pytest.param(
        {"complainant": {"name": "  ", "address": "Thane", "district": "Thane"}},
        Status.NEEDS_REVIEW,
        "MISSING_MANDATORY_FIELDS",
        [("complainant.name", "MISSING")],
        [],
        id="blank-name-counts-as-missing",
    ),
    pytest.param(
        {"purchase": {"date": uncertain("2025-03-15"), "consideration_paid": None}},
        Status.NEEDS_REVIEW,
        "MISSING_MANDATORY_FIELDS",
        [("purchase.date", "UNCERTAIN"), ("purchase.consideration_paid", "MISSING")],
        [],
        id="amount-missing-and-date-uncertain",
    ),
    pytest.param(
        {"defect_or_deficiency": {"first_noticed_date": "2025-04-01"}},
        Status.NEEDS_REVIEW,
        "MISSING_MANDATORY_FIELDS",
        [("defect_or_deficiency.description", "MISSING")],
        [],
        id="defect-description-missing",
    ),
    pytest.param(
        {"product_or_service": {}},
        Status.NEEDS_REVIEW,
        "MISSING_MANDATORY_FIELDS",
        [("product_or_service.description", "MISSING")],
        [],
        id="product-description-missing",
    ),
    pytest.param(
        {"relief_sought": []},
        Status.NEEDS_REVIEW,
        "MISSING_MANDATORY_FIELDS",
        [("relief_sought", "MISSING")],
        [],
        id="no-relief-at-all",
    ),
    pytest.param(
        {"relief_sought": [{}]},
        Status.NEEDS_REVIEW,
        "MISSING_MANDATORY_FIELDS",
        [("relief_sought[1].type", "MISSING")],
        [],
        id="relief-type-missing",
    ),
    pytest.param(
        {"relief_sought": [{"type": uncertain("REPLACEMENT")}]},
        Status.NEEDS_REVIEW,
        "MISSING_MANDATORY_FIELDS",
        [("relief_sought[1].type", "UNCERTAIN")],
        [],
        id="relief-type-uncertain",
    ),
    pytest.param(
        {"relief_sought": [{"type": "REFUND"}, {}]},
        Status.OK,
        "COMPLETE",
        [],
        [],
        id="one-good-relief-among-two-is-enough",
    ),
    pytest.param(
        {"relief_sought": [{}, {"type": uncertain("REFUND")}]},
        Status.NEEDS_REVIEW,
        "MISSING_MANDATORY_FIELDS",
        [("relief_sought[1].type", "UNCERTAIN")],
        [],
        id="two-bad-reliefs-uncertain-wins",
    ),
]


@pytest.mark.parametrize(("changes", "status", "reason", "fields", "docs"), CASES)
def test_expected_results(
    changes: dict[str, Any],
    status: Status,
    reason: str,
    fields: list[tuple[str, str]],
    docs: list[str] | None,
) -> None:
    result = check_completeness(make_case(**changes))
    assert result.status is status
    assert result.reason_code == reason
    assert read_fields(result) == fields
    assert read_missing_documents(result) == docs
    assert result.evidence["documents_asked"] == (docs is not None)


@pytest.mark.parametrize(("changes", "status", "reason", "fields", "docs"), CASES)
def test_every_result_has_required_parts(
    changes: dict[str, Any],
    status: Status,
    reason: str,
    fields: list[tuple[str, str]],
    docs: list[str] | None,
) -> None:
    result = check_completeness(make_case(**changes))
    assert result.rule == "completeness"
    assert result.key in COMPLETENESS_RESULT_KEYS
    assert result.message
    assert result.legal_basis == (LEGAL_BASIS_NOTE,)
    assert result.next_actions == ()
    for value in result.evidence.values():
        assert not isinstance(value, float)


@pytest.mark.parametrize(("changes", "status", "reason", "fields", "docs"), CASES)
def test_follow_up_question_only_when_review_is_needed(
    changes: dict[str, Any],
    status: Status,
    reason: str,
    fields: list[tuple[str, str]],
    docs: list[str] | None,
) -> None:
    result = check_completeness(make_case(**changes))
    if status is Status.NEEDS_REVIEW:
        question = result.evidence[FOLLOW_UP_QUESTION_KEY]
        assert isinstance(question, str)
        assert question.strip()
    else:
        assert FOLLOW_UP_QUESTION_KEY not in result.evidence


def test_result_keys_are_four_distinct_outcomes() -> None:
    assert len(COMPLETENESS_RESULT_KEYS) == 4
    assert len(set(COMPLETENESS_RESULT_KEYS)) == 4
    assert {key.split("/")[1] for key in COMPLETENESS_RESULT_KEYS} == {
        param.values[2] for param in CASES
    }


def test_legal_basis_says_this_is_not_a_statutory_test() -> None:
    assert "not a statutory test" in LEGAL_BASIS_NOTE


# ---------------------------------------------------------------------------
# Nothing known, priority and the public helpers
# ---------------------------------------------------------------------------

ALL_FIELDS_IN_PRIORITY_ORDER = [
    ("complainant.name", "your name"),
    ("complainant.address", "your address"),
    ("complainant.district", "the district where you live"),
    ("opposite_parties", "who you are complaining about (the seller or company)"),
    ("product_or_service.description", "what you bought or the service you used"),
    ("purchase.date", "the purchase date"),
    ("purchase.consideration_paid", "the amount you paid"),
    ("defect_or_deficiency.description", "what went wrong"),
    ("defect_or_deficiency.first_noticed_date", "the date you first noticed the problem"),
    ("relief_sought", "what you want (a refund, replacement, repair or compensation)"),
]


def test_nothing_known_lists_all_ten_fields_in_priority_order() -> None:
    result = check_completeness(empty_case())
    assert result.key == "NEEDS_REVIEW/MISSING_MANDATORY_FIELDS"
    assert result.evidence["missing_field_count"] == 10
    for number, (path, label) in enumerate(ALL_FIELDS_IN_PRIORITY_ORDER, start=1):
        assert result.evidence[f"missing_field_{number}"] == path
        assert result.evidence[f"missing_field_{number}_label"] == label
        assert result.evidence[f"missing_field_{number}_status"] == "MISSING"
    assert result.evidence["documents_asked"] is False
    assert "missing_document_count" not in result.evidence
    assert result.evidence["expected_documents"] == "invoice"


def test_missing_fields_beat_the_documents_question() -> None:
    case = make_case(context={}, opposite_parties=[])
    result = check_completeness(case)
    assert result.reason_code == "MISSING_MANDATORY_FIELDS"
    assert result.evidence["documents_asked"] is False


def test_find_missing_fields_returns_typed_entries() -> None:
    gaps = find_missing_fields(empty_case())
    assert gaps[0] == MissingField("complainant.name", "your name", FieldStatus.MISSING)
    assert [gap.path for gap in gaps] == [path for path, _ in ALL_FIELDS_IN_PRIORITY_ORDER]
    assert find_missing_fields(make_case()) == []


def test_complete_evidence() -> None:
    result = check_completeness(make_case())
    assert result.evidence["missing_field_count"] == 0
    assert result.evidence["expected_documents"] == "invoice; warranty_card; complaint_records"
    assert result.evidence["documents_asked"] is True
    assert result.evidence["missing_document_count"] == 0


@pytest.mark.parametrize(
    ("warranty", "prior", "expected"),
    [
        (
            {"months": 12},
            [{"date": "2025-05-01"}],
            ["invoice", "warranty_card", "complaint_records"],
        ),
        ({"months": 12}, [], ["invoice", "warranty_card"]),
        ({"months": 0}, [{"date": "2025-05-01"}], ["invoice", "complaint_records"]),
        ({}, [], ["invoice"]),
        ({"months": uncertain(12)}, [], ["invoice"]),
    ],
)
def test_expected_documents(
    warranty: dict[str, Any], prior: list[dict[str, Any]], expected: list[str]
) -> None:
    case = make_case(warranty=warranty, prior_complaints=prior)
    assert [spec.key for spec in expected_documents(case)] == expected


def test_document_specs_have_stable_keys() -> None:
    assert DOCUMENT_INVOICE.key == "invoice"
    assert DOCUMENT_WARRANTY_CARD.key == "warranty_card"
    assert DOCUMENT_COMPLAINT_RECORDS.key == "complaint_records"


def test_documents_never_asked_is_not_the_same_as_having_none() -> None:
    never_asked = check_documents(make_case(context={}))
    assert never_asked.asked is False
    assert never_asked.missing == ()
    none_held = check_documents(make_case(context={"documents_available": []}))
    assert none_held.asked is True
    assert len(none_held.missing) == 3


def test_uncertain_document_list_counts_as_not_asked() -> None:
    case = make_case(context={"documents_available": uncertain(["invoice"])})
    check = check_documents(case)
    assert check.asked is False
    assert check.missing == ()


# ---------------------------------------------------------------------------
# Messages and questions
# ---------------------------------------------------------------------------


def test_message_for_nothing_known_lists_every_field() -> None:
    result = check_completeness(empty_case())
    assert result.message.startswith(
        "To prepare the notice we still need: your name, your address, "
        "the district where you live, who you are complaining about (the seller or company),"
    )
    assert result.message.endswith(
        "the date you first noticed the problem and what you want "
        "(a refund, replacement, repair or compensation)."
    )
    assert result.evidence[FOLLOW_UP_QUESTION_KEY] == "Could you tell us your name?"


def test_message_mixes_missing_and_uncertain_fields() -> None:
    case = make_case(purchase={"date": uncertain("2025-03-15"), "consideration_paid": None})
    result = check_completeness(case)
    assert result.message == (
        "To prepare the notice we still need: the amount you paid. "
        "Please also confirm: the purchase date."
    )
    assert result.evidence[FOLLOW_UP_QUESTION_KEY] == "Please confirm the purchase date."


def test_message_with_only_uncertain_fields() -> None:
    case = make_case(
        complainant={"name": "Ramesh", "address": "Thane", "district": uncertain("Thane")}
    )
    result = check_completeness(case)
    assert result.message == "Please confirm: the district where you live."
    assert result.evidence[FOLLOW_UP_QUESTION_KEY] == "Please confirm the district where you live."


def test_party_labels_for_one_party_and_several() -> None:
    single = check_completeness(make_case(opposite_parties=[{"address": "Mumbai"}]))
    assert single.message == (
        "To prepare the notice we still need: the name of the seller or company."
    )
    several = check_completeness(
        make_case(opposite_parties=[{"name": "Acme", "address": "Mumbai"}, {"name": "Beta"}])
    )
    assert several.message == (
        "To prepare the notice we still need: the address of opposite party 2."
    )


def test_message_when_documents_were_not_asked() -> None:
    result = check_completeness(make_case(context={}))
    assert "We have the details we need for the notice." in result.message
    assert "We have not yet asked which documents you have." in result.message
    assert result.evidence[FOLLOW_UP_QUESTION_KEY] == (
        "Which of these documents do you have: the invoice or bill, the warranty card and "
        "records of your earlier complaints?"
    )


def test_documents_question_with_a_single_expected_document() -> None:
    case = make_case(warranty={"months": 0}, prior_complaints=[], context={})
    result = check_completeness(case)
    assert result.evidence[FOLLOW_UP_QUESTION_KEY] == (
        "Which of these documents do you have: the invoice or bill?"
    )


def test_message_when_documents_are_missing() -> None:
    result = check_completeness(make_case(context={"documents_available": ["invoice"]}))
    assert (
        "these documents are not among the ones you said you have: the warranty card and "
        "records of your earlier complaints."
    ) in result.message
    assert "You can still prepare the notice" in result.message
    assert FOLLOW_UP_QUESTION_KEY not in result.evidence


def test_message_when_complete() -> None:
    result = check_completeness(make_case())
    assert "All the details we need to prepare the notice are present" in result.message
    assert "only checks that details were given, not that they are correct" in result.message


def test_messages_make_no_prediction() -> None:
    forbidden = ("will win", "will succeed", "your complaint will", "strong case", "you will get")
    results = [check_completeness(empty_case())]
    results += [check_completeness(make_case(**param.values[0])) for param in CASES]
    for result in results:
        text = result.message.lower()
        for phrase in forbidden:
            assert phrase not in text


@pytest.mark.parametrize(
    ("items", "expected"),
    [([], ""), (["a"], "a"), (["a", "b"], "a and b"), (["a", "b", "c"], "a, b and c")],
)
def test_join(items: list[str], expected: str) -> None:
    assert _join(items) == expected


# ---------------------------------------------------------------------------
# Property tests (Hypothesis) with an independently written oracle
# ---------------------------------------------------------------------------

DOC_NAMES = ["invoice", "warranty_card", "complaint_records", "photos"]

text_states = st.sampled_from(["provided", "missing", "uncertain", "blank"])
other_states = st.sampled_from(["provided", "missing", "uncertain"])

specs = st.fixed_dictionaries(
    {
        "complainant": st.tuples(text_states, text_states, text_states),
        "parties": st.lists(st.tuples(text_states, text_states), max_size=3),
        # description, purchase date, amount, defect description, defect date
        "case": st.tuples(text_states, other_states, other_states, text_states, other_states),
        "relief": st.lists(other_states, max_size=3),
        "docs": st.none() | st.lists(st.sampled_from(DOC_NAMES), max_size=4),
        "months": st.none() | st.integers(min_value=0, max_value=24),
        "prior_count": st.integers(min_value=0, max_value=2),
    }
)


def shape(state: str, good: Any) -> Any:
    """Turn a field state into Case input."""
    if state == "provided":
        return good
    if state == "missing":
        return None
    if state == "uncertain":
        return uncertain(good)
    return "  "  # blank text


def build_random(spec: dict[str, Any]) -> Case:
    name, address, district = spec["complainant"]
    description, date_state, amount, defect, defect_date = spec["case"]
    return Case.model_validate(
        {
            "meta": META,
            "complainant": {
                "name": shape(name, "Ramesh"),
                "address": shape(address, "Thane"),
                "district": shape(district, "Thane"),
            },
            "opposite_parties": [
                {"name": shape(n, "Acme"), "address": shape(a, "Mumbai")}
                for n, a in spec["parties"]
            ],
            "product_or_service": {"description": shape(description, "split AC")},
            "purchase": {
                "date": shape(date_state, "2025-03-15"),
                "consideration_paid": shape(amount, "42000"),
            },
            "defect_or_deficiency": {
                "description": shape(defect, "not cooling"),
                "first_noticed_date": shape(defect_date, "2025-04-01"),
            },
            "relief_sought": [{"type": shape(state, "REFUND")} for state in spec["relief"]],
            "warranty": {"months": spec["months"]},
            "prior_complaints": [{} for _ in range(spec["prior_count"])],
            "context": {"documents_available": spec["docs"]},
        }
    )


def oracle_gap_count(spec: dict[str, Any]) -> int:
    """Independent count of missing or uncertain mandatory details."""
    total = sum(state != "provided" for state in spec["complainant"])
    parties = spec["parties"]
    if not parties:
        total += 1
    total += sum(state != "provided" for pair in parties for state in pair)
    total += sum(state != "provided" for state in spec["case"])
    relief = spec["relief"]
    if not relief or "provided" not in relief:
        total += 1
    return total


def oracle_expected_documents(spec: dict[str, Any]) -> list[str]:
    keys = ["invoice"]
    months = spec["months"]
    if months is not None and months > 0:
        keys.append("warranty_card")
    if spec["prior_count"] > 0:
        keys.append("complaint_records")
    return keys


def oracle_key(spec: dict[str, Any]) -> str:
    if oracle_gap_count(spec) > 0:
        return "NEEDS_REVIEW/MISSING_MANDATORY_FIELDS"
    docs = spec["docs"]
    if docs is None:
        return "NEEDS_REVIEW/DOCUMENTS_NOT_ASKED"
    held = set(docs)
    if any(key not in held for key in oracle_expected_documents(spec)):
        return "FLAGGED/MISSING_DOCUMENTS"
    return "OK/COMPLETE"


@settings(max_examples=200, deadline=None)
@given(spec=specs)
def test_property_result_is_well_formed(spec: dict[str, Any]) -> None:
    case = build_random(spec)
    result = check_completeness(case)
    assert result.key in COMPLETENESS_RESULT_KEYS
    assert result.next_actions == ()
    for value in result.evidence.values():
        assert not isinstance(value, float)
    assert (FOLLOW_UP_QUESTION_KEY in result.evidence) == (result.status is Status.NEEDS_REVIEW)
    assert result.evidence["missing_field_count"] == len(find_missing_fields(case))


@settings(max_examples=200, deadline=None)
@given(spec=specs)
def test_property_matches_independent_oracle(spec: dict[str, Any]) -> None:
    case = build_random(spec)
    result = check_completeness(case)
    assert result.evidence["missing_field_count"] == oracle_gap_count(spec)
    assert result.key == oracle_key(spec)


@settings(max_examples=200, deadline=None)
@given(spec=specs)
def test_property_documents_match_oracle(spec: dict[str, Any]) -> None:
    check = check_documents(build_random(spec))
    expected = oracle_expected_documents(spec)
    assert [item.key for item in check.expected] == expected
    assert check.asked == (spec["docs"] is not None)
    if check.asked:
        held = set(spec["docs"])
        assert [item.key for item in check.missing] == [k for k in expected if k not in held]
    else:
        assert check.missing == ()


@settings(max_examples=200, deadline=None)
@given(spec=specs)
def test_property_filling_a_field_removes_exactly_one_gap(spec: dict[str, Any]) -> None:
    original_state = spec["complainant"][0]
    before = len(find_missing_fields(build_random(spec)))
    filled = {**spec, "complainant": ("provided", *spec["complainant"][1:])}
    after = len(find_missing_fields(build_random(filled)))
    assert after == before - (0 if original_state == "provided" else 1)
