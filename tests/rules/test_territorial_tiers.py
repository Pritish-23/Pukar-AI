"""Territorial results for cases above the District Commission level.

Uses the real legal configs. District-level criteria are tested in
``test_territorial.py``.
"""

from datetime import date, datetime
from typing import Any

import pytest

from pukar.rules.engine import RulesConfig, load_rules_config
from pukar.rules.territorial import check_territorial_jurisdiction
from pukar.schema.case import Case

PLACE = {"district": "Pune", "state": "Maharashtra"}


@pytest.fixture(scope="module")
def config() -> RulesConfig:
    return load_rules_config()


def make_case(paid: Any) -> Case:
    return Case.model_validate(
        {
            "meta": {
                "case_id": "test-case",
                "language": "en",
                "reference_date": date(2026, 11, 21),
                "created_at": datetime(2026, 11, 21, 10, 0),
            },
            "complainant": PLACE,
            "purchase": {"consideration_paid": paid, **PLACE},
        }
    )


@pytest.mark.parametrize(
    ("paid", "tier"),
    [
        ("5000000.01", "STATE"),
        ("20000000", "STATE"),
        ("20000000.01", "NATIONAL"),
    ],
)
def test_higher_tiers_list_no_districts(config: RulesConfig, paid: str, tier: str) -> None:
    result = check_territorial_jurisdiction(
        make_case(paid), config.territorial, config.jurisdiction
    )
    assert result.key == "NEEDS_REVIEW/HIGHER_TIER_NOT_COVERED"
    assert result.evidence == {"tier": tier}
    assert f"{tier.title()} Commission" in result.message
    assert "Pune" not in result.message
    assert result.legal_basis


@pytest.mark.parametrize("paid", ["5000000", "42000", None, {"status": "UNCERTAIN"}])
def test_district_or_unknown_amount_still_lists_districts(config: RulesConfig, paid: Any) -> None:
    result = check_territorial_jurisdiction(
        make_case(paid), config.territorial, config.jurisdiction
    )
    assert result.key == "OK/CANDIDATES_FOUND"
    assert result.evidence["candidate_1"] == "Pune, Maharashtra"


def test_without_tier_config_the_amount_is_not_looked_at(config: RulesConfig) -> None:
    result = check_territorial_jurisdiction(make_case("30000000"), config.territorial)
    assert result.key == "OK/CANDIDATES_FOUND"