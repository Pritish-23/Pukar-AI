"""Tests for the territorial-jurisdiction rule (build plan, section 3.3).

Unit tests use the real ``territorial.yaml`` (a local file) and in-memory cases;
they never touch the network or a model. The rule returns CANDIDATE districts
under Section 34(2) and must never give a single verdict. Property tests use
Hypothesis.
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from pukar.config_loader import CriterionCode, load_territorial
from pukar.rules.consumer_status import FOLLOW_UP_QUESTION_KEY
from pukar.rules.territorial import (
    TERRITORIAL_RESULT_KEYS,
    _join,
    check_territorial_jurisdiction,
)
from pukar.rules.types import EvidenceValue, RuleResult
from pukar.schema.case import Case, Tracked
from pukar.schema.common import Status

CONFIG = load_territorial()

# A place is (district, state); ``None`` means unknown (MISSING).
Place = tuple[str, str | None] | None

T: Place = ("Thane", "Maharashtra")
M: Place = ("Mumbai", "Maharashtra")
P: Place = ("Pune", "Maharashtra")

# Wording of the "missing details" list, typed here independently of the rule.
COMPLAINANT_MISSING = "the district where you live or work"
PURCHASE_MISSING = "the district where the purchase or booking took place"
SELLER_MISSING = "the district where the seller or company is based"


def _location(place: Place) -> dict[str, Any]:
    district, state = place if place is not None else (None, None)
    return {"district": district, "state": state}


def make_case(
    complainant: Place = None,
    purchase: Place = None,
    parties: Sequence[Place] = (),
) -> Case:
    """Build a minimal Case from (district, state) places."""
    return Case.model_validate(
        {
            "meta": {
                "case_id": "test-case",
                "language": "hinglish",
                "reference_date": "2026-11-21",
                "created_at": datetime(2026, 11, 21, 10, 0),
            },
            "complainant": _location(complainant),
            "purchase": _location(purchase),
            "opposite_parties": [_location(party) for party in parties],
        }
    )


def clauses(*letters: str) -> str:
    """Expected criteria text, e.g. clauses('c', 'd') -> 'Section 34(2)(c); Section 34(2)(d)'."""
    return "; ".join(f"Section 34(2)({letter})" for letter in letters)


def candidates_of(result: RuleResult) -> list[tuple[EvidenceValue, EvidenceValue, EvidenceValue]]:
    """Read (name, criteria, needs_permission) for each candidate from the evidence."""
    count = result.evidence["candidate_count"]
    assert isinstance(count, int)
    return [
        (
            result.evidence[f"candidate_{i}"],
            result.evidence[f"candidate_{i}_criteria"],
            result.evidence[f"candidate_{i}_needs_permission"],
        )
        for i in range(1, count + 1)
    ]


# Expected results are typed here on purpose: an independent check on the rule.
CASES = [
    pytest.param(
        {"complainant": T, "purchase": T, "parties": [M]},
        Status.OK,
        "CANDIDATES_FOUND",
        [
            ("Thane, Maharashtra", clauses("c", "d"), False),
            ("Mumbai, Maharashtra", clauses("a"), False),
        ],
        None,
        id="typical",
    ),
    pytest.param(
        {"complainant": T},
        Status.OK,
        "CANDIDATES_FOUND",
        [("Thane, Maharashtra", clauses("d"), False)],
        f"{PURCHASE_MISSING}; {SELLER_MISSING}",
        id="complainant-only",
    ),
    pytest.param(
        {"purchase": T},
        Status.OK,
        "CANDIDATES_FOUND",
        [("Thane, Maharashtra", clauses("c"), False)],
        f"{COMPLAINANT_MISSING}; {SELLER_MISSING}",
        id="purchase-only",
    ),
    pytest.param(
        {"parties": [M]},
        Status.OK,
        "CANDIDATES_FOUND",
        [("Mumbai, Maharashtra", clauses("a"), False)],
        f"{COMPLAINANT_MISSING}; {PURCHASE_MISSING}",
        id="seller-only",
    ),
    pytest.param(
        {},
        Status.NEEDS_REVIEW,
        "MISSING_LOCATION_DETAILS",
        [],
        f"{COMPLAINANT_MISSING}; {PURCHASE_MISSING}; {SELLER_MISSING}",
        id="nothing-known",
    ),
    pytest.param(
        {"complainant": T, "parties": [T, P]},
        Status.OK,
        "CANDIDATES_FOUND",
        [
            ("Thane, Maharashtra", clauses("b", "d"), False),
            ("Pune, Maharashtra", clauses("b"), True),
        ],
        PURCHASE_MISSING,
        id="two-parties-in-different-places",
    ),
    pytest.param(
        {"complainant": T, "purchase": T, "parties": [M, M]},
        Status.OK,
        "CANDIDATES_FOUND",
        [
            ("Thane, Maharashtra", clauses("c", "d"), False),
            ("Mumbai, Maharashtra", clauses("a"), False),
        ],
        None,
        id="two-parties-in-same-place",
    ),
    pytest.param(
        {"complainant": T, "purchase": T, "parties": [M, None]},
        Status.OK,
        "CANDIDATES_FOUND",
        [
            ("Thane, Maharashtra", clauses("c", "d"), False),
            ("Mumbai, Maharashtra", clauses("b"), True),
        ],
        "the district of opposite party 2",
        id="two-parties-one-unknown",
    ),
    pytest.param(
        {"parties": [M, M, P]},
        Status.OK,
        "CANDIDATES_FOUND",
        [("Mumbai, Maharashtra", clauses("b"), True), ("Pune, Maharashtra", clauses("b"), True)],
        f"{COMPLAINANT_MISSING}; {PURCHASE_MISSING}",
        id="three-parties-two-share-a-district",
    ),
    pytest.param(
        {
            "complainant": ("Aurangabad", "Maharashtra"),
            "purchase": ("Aurangabad", "Maharashtra"),
            "parties": [("Aurangabad", "Bihar")],
        },
        Status.OK,
        "CANDIDATES_FOUND",
        [
            ("Aurangabad, Maharashtra", clauses("c", "d"), False),
            ("Aurangabad, Bihar", clauses("a"), False),
        ],
        None,
        id="same-district-name-in-two-states",
    ),
    pytest.param(
        {
            "complainant": ("Thane ", None),
            "purchase": ("THANE", "Maharashtra"),
            "parties": [("thane", "maharashtra")],
        },
        Status.OK,
        "CANDIDATES_FOUND",
        [("Thane, Maharashtra", clauses("a", "c", "d"), False)],
        None,
        id="case-spacing-and-state-merge",
    ),
    pytest.param(
        {
            "complainant": ("Thane", None),
            "purchase": ("Thane", None),
            "parties": [("Mumbai", None)],
        },
        Status.OK,
        "CANDIDATES_FOUND",
        [("Thane", clauses("c", "d"), False), ("Mumbai", clauses("a"), False)],
        None,
        id="no-state-anywhere",
    ),
    pytest.param(
        {"complainant": ("  ", "Maharashtra"), "parties": [M]},
        Status.OK,
        "CANDIDATES_FOUND",
        [("Mumbai, Maharashtra", clauses("a"), False)],
        f"{COMPLAINANT_MISSING}; {PURCHASE_MISSING}",
        id="blank-district-counts-as-missing",
    ),
    pytest.param(
        {"complainant": T, "purchase": T, "parties": [None]},
        Status.OK,
        "CANDIDATES_FOUND",
        [("Thane, Maharashtra", clauses("c", "d"), False)],
        SELLER_MISSING,
        id="single-opposite-party-unknown",
    ),
]


@pytest.mark.parametrize(("places", "status", "reason", "expected", "missing"), CASES)
def test_expected_results(
    places: dict[str, Any],
    status: Status,
    reason: str,
    expected: list[tuple[str, str, bool]],
    missing: str | None,
) -> None:
    result = check_territorial_jurisdiction(make_case(**places), CONFIG)
    assert result.status is status
    assert result.reason_code == reason
    assert candidates_of(result) == expected
    assert result.evidence.get("missing_details") == missing


@pytest.mark.parametrize(("places", "status", "reason", "expected", "missing"), CASES)
def test_every_result_has_required_parts(
    places: dict[str, Any],
    status: Status,
    reason: str,
    expected: list[tuple[str, str, bool]],
    missing: str | None,
) -> None:
    result = check_territorial_jurisdiction(make_case(**places), CONFIG)
    assert result.rule == "territorial_jurisdiction"
    assert result.key in TERRITORIAL_RESULT_KEYS
    assert result.message
    assert result.legal_basis[: len(CONFIG.legal_basis)] == CONFIG.legal_basis
    assert result.next_actions == ()


@pytest.mark.parametrize(("places", "status", "reason", "expected", "missing"), CASES)
def test_follow_up_question_only_when_no_candidate(
    places: dict[str, Any],
    status: Status,
    reason: str,
    expected: list[tuple[str, str, bool]],
    missing: str | None,
) -> None:
    result = check_territorial_jurisdiction(make_case(**places), CONFIG)
    if status is Status.NEEDS_REVIEW:
        question = result.evidence[FOLLOW_UP_QUESTION_KEY]
        assert isinstance(question, str)
        assert question.endswith("?")
    else:
        assert FOLLOW_UP_QUESTION_KEY not in result.evidence


def _basis_for(*codes: CriterionCode) -> tuple[str, ...]:
    return tuple(f"{CONFIG.criterion(c).clause}: {CONFIG.criterion(c).text}" for c in codes)


def test_legal_basis_cites_only_the_criteria_used() -> None:
    typical = check_territorial_jurisdiction(make_case(T, T, [M]), CONFIG)
    assert typical.legal_basis == CONFIG.legal_basis + _basis_for(
        CriterionCode.ALL_OPPOSITE_PARTIES,
        CriterionCode.CAUSE_OF_ACTION,
        CriterionCode.COMPLAINANT,
    )
    differ = check_territorial_jurisdiction(make_case(T, None, [T, P]), CONFIG)
    assert differ.legal_basis == CONFIG.legal_basis + _basis_for(
        CriterionCode.ANY_OPPOSITE_PARTY_WITH_PERMISSION,
        CriterionCode.COMPLAINANT,
    )


def test_evidence_keys_are_flat_and_complete() -> None:
    result = check_territorial_jurisdiction(make_case(T, T, [M]), CONFIG)
    assert set(result.evidence) == {
        "candidate_count",
        "candidate_1",
        "candidate_1_criteria",
        "candidate_1_needs_permission",
        "candidate_2",
        "candidate_2_criteria",
        "candidate_2_needs_permission",
    }
    assert result.evidence["candidate_count"] == 2


def test_message_lists_candidates_and_is_not_a_decision() -> None:
    result = check_territorial_jurisdiction(make_case(T, T, [M]), CONFIG)
    assert "Thane, Maharashtra (Section 34(2)(c), Section 34(2)(d))" in result.message
    assert "Mumbai, Maharashtra (Section 34(2)(a))" in result.message
    assert "list of options" in result.message
    assert "not a decision" in result.message
    assert "permission" not in result.message
    assert "may add more options" not in result.message


def test_message_names_the_district_that_needs_permission() -> None:
    result = check_territorial_jurisdiction(make_case(T, None, [T, P]), CONFIG)
    assert "For Pune, Maharashtra, the Act requires the District Commission's permission." in (
        result.message
    )
    assert "For Thane" not in result.message
    assert (
        "Telling us the district where the purchase or booking took place may add more options."
        in result.message
    )


def test_message_joins_several_districts_needing_permission() -> None:
    result = check_territorial_jurisdiction(make_case(None, None, [M, M, P]), CONFIG)
    assert "For Mumbai, Maharashtra and Pune, Maharashtra, the Act requires" in result.message


def test_message_asks_for_what_is_missing() -> None:
    result = check_territorial_jurisdiction(make_case(T), CONFIG)
    assert (
        "Telling us the district where the purchase or booking took place and the district "
        "where the seller or company is based may add more options."
    ) in result.message


def test_message_when_nothing_is_known() -> None:
    result = check_territorial_jurisdiction(make_case(), CONFIG)
    assert result.message.startswith("We cannot yet list the districts")
    assert result.evidence["candidate_count"] == 0


def test_messages_make_no_verdict_or_prediction() -> None:
    forbidden = (
        "you should file in",
        "the correct district",
        "the right district",
        "best district",
        "will win",
        "will succeed",
        "your complaint will",
    )
    for param in CASES:
        result = check_territorial_jurisdiction(make_case(**param.values[0]), CONFIG)
        text = result.message.lower()
        for phrase in forbidden:
            assert phrase not in text


def test_uncertain_district_is_not_used() -> None:
    case = make_case(None, None, [M])
    case.complainant.district = Tracked.uncertain("Thane")
    result = check_territorial_jurisdiction(case, CONFIG)
    assert candidates_of(result) == [("Mumbai, Maharashtra", clauses("a"), False)]
    missing = result.evidence["missing_details"]
    assert isinstance(missing, str)
    assert missing.startswith(COMPLAINANT_MISSING)


@pytest.mark.parametrize(
    ("items", "expected"),
    [
        ([], ""),
        (["a"], "a"),
        (["a", "b"], "a and b"),
        (["a", "b", "c"], "a, b and c"),
    ],
)
def test_join(items: list[str], expected: str) -> None:
    assert _join(items) == expected


# ---------------------------------------------------------------------------
# Property tests (Hypothesis)
# ---------------------------------------------------------------------------

DISTRICTS = ["Thane", "Mumbai", "Pune", "Nashik"]
places = st.none() | st.tuples(st.sampled_from(DISTRICTS), st.none() | st.just("Maharashtra"))
party_lists = st.lists(places, max_size=4)
CLAUSE_ORDER = [item.clause for item in CONFIG.criteria]


def _district_part(name: EvidenceValue) -> str:
    return str(name).split(",")[0].casefold()


@settings(max_examples=200, deadline=None)
@given(complainant=places, purchase=places, parties=party_lists)
def test_property_result_is_well_formed(
    complainant: Place, purchase: Place, parties: list[Place]
) -> None:
    result = check_territorial_jurisdiction(make_case(complainant, purchase, parties), CONFIG)
    assert result.key in TERRITORIAL_RESULT_KEYS
    assert result.next_actions == ()
    count = result.evidence["candidate_count"]
    assert isinstance(count, int)
    numbered = [k for k in result.evidence if k.startswith("candidate_") and k != "candidate_count"]
    assert len(numbered) == 3 * count
    for value in result.evidence.values():
        assert not isinstance(value, float)
    anything_known = any(place is not None for place in [complainant, purchase, *parties])
    assert (result.status is Status.OK) == anything_known
    assert (count > 0) == anything_known


@settings(max_examples=200, deadline=None)
@given(complainant=places, purchase=places, parties=party_lists)
def test_property_every_provided_place_is_listed_once(
    complainant: Place, purchase: Place, parties: list[Place]
) -> None:
    result = check_territorial_jurisdiction(make_case(complainant, purchase, parties), CONFIG)
    names = [_district_part(name) for name, _, _ in candidates_of(result)]
    provided = {p[0].casefold() for p in [complainant, purchase, *parties] if p is not None}
    assert len(names) == len(set(names))
    assert set(names) == provided


@settings(max_examples=200, deadline=None)
@given(complainant=places, purchase=places, parties=party_lists)
def test_property_clauses_are_ordered_and_permission_flag_is_exact(
    complainant: Place, purchase: Place, parties: list[Place]
) -> None:
    result = check_territorial_jurisdiction(make_case(complainant, purchase, parties), CONFIG)
    for _, criteria, needs_permission in candidates_of(result):
        listed = str(criteria).split("; ")
        assert listed == sorted(set(listed), key=CLAUSE_ORDER.index)
        assert needs_permission == (listed == [CLAUSE_ORDER[1]])


@settings(max_examples=200, deadline=None)
@given(complainant=places, purchase=places, parties=party_lists)
def test_property_all_parties_clause_needs_every_party_in_one_district(
    complainant: Place, purchase: Place, parties: list[Place]
) -> None:
    result = check_territorial_jurisdiction(make_case(complainant, purchase, parties), CONFIG)
    for _, criteria, _ in candidates_of(result):
        if CLAUSE_ORDER[0] in str(criteria).split("; ") and len(parties) > 1:
            districts = {p[0].casefold() for p in parties if p is not None}
            assert all(p is not None for p in parties)
            assert len(districts) == 1
