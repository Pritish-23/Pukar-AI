"""Territorial jurisdiction of the District Commission (build plan, section 3.3).

Legal basis: Section 34(2), Consumer Protection Act, 2019. A complaint can be
instituted in a District Commission within whose local limits one of four
connections exists (criteria and wording come from ``config/legal/territorial.yaml``):

* (a) the opposite party, or each of several opposite parties, is based there;
* (b) any one of several opposite parties is based there, with the Commission's
  permission;
* (c) the cause of action arose there, wholly or in part;
* (d) the complainant resides or personally works for gain there.

The rule returns CANDIDATE districts, never a single verdict: more than one
Commission can qualify, and whether a connection applies on the facts is a legal
question. It covers the District Commission only; the State and National
Commissions' territorial provisions are not encoded. So when the amount paid puts
the case above the District level, no districts are listed and the result asks
for review.

Only PROVIDED values are used. This module reads no files, never reads the clock
and prints nothing.
"""

from dataclasses import dataclass, field
from typing import Final, NamedTuple

from pukar.config_loader import CriterionCode, JurisdictionConfig, TerritorialConfig
from pukar.rules.consumer_status import FOLLOW_UP_QUESTION_KEY
from pukar.rules.jurisdiction import determine_tier
from pukar.rules.types import EvidenceValue, RuleResult
from pukar.schema.case import Case, Tracked
from pukar.schema.common import FieldStatus, Status, Tier

RULE_NAME: Final = "territorial_jurisdiction"

CANDIDATES_FOUND: Final = "CANDIDATES_FOUND"
MISSING_LOCATION_DETAILS: Final = "MISSING_LOCATION_DETAILS"
HIGHER_TIER_NOT_COVERED: Final = "HIGHER_TIER_NOT_COVERED"

# Every STATUS/REASON_CODE this rule can return (used by the actions.yaml
# coverage test in Step 1.14).
TERRITORIAL_RESULT_KEYS: Final[tuple[str, ...]] = (
    f"{Status.OK.value}/{CANDIDATES_FOUND}",
    f"{Status.NEEDS_REVIEW.value}/{MISSING_LOCATION_DETAILS}",
    f"{Status.NEEDS_REVIEW.value}/{HIGHER_TIER_NOT_COVERED}",
)

_CODE_ORDER: Final = tuple(CriterionCode)

_COMPLAINANT_MISSING: Final = "the district where you live or work"
_PURCHASE_MISSING: Final = "the district where the purchase or booking took place"
_SELLER_MISSING: Final = "the district where the seller or company is based"


class _Place(NamedTuple):
    district: str
    state: str  # empty string when unknown


@dataclass
class _Candidate:
    """A district reached by one or more statutory criteria."""

    district: str
    state: str
    codes: list[CriterionCode] = field(default_factory=list)

    @property
    def name(self) -> str:
        return f"{self.district}, {self.state}" if self.state else self.district

    @property
    def needs_permission(self) -> bool:
        """True when the only connection is clause (b), which needs permission."""
        return set(self.codes) == {CriterionCode.ANY_OPPOSITE_PARTY_WITH_PERMISSION}


def _clean(item: Tracked[str]) -> str | None:
    """Return the text (whitespace collapsed) only if PROVIDED and not blank."""
    if item.status is FieldStatus.PROVIDED and item.value is not None:
        text = " ".join(item.value.split())
        return text or None
    return None


def _place(district: Tracked[str], state: Tracked[str]) -> _Place | None:
    name = _clean(district)
    if name is None:
        return None
    return _Place(name, _clean(state) or "")


def _same_place(first: _Place, second: _Place) -> bool:
    """Same district (ignoring case); states must agree unless one is unknown."""
    if first.district.casefold() != second.district.casefold():
        return False
    return not first.state or not second.state or first.state.casefold() == second.state.casefold()


def _add(candidates: list[_Candidate], place: _Place, code: CriterionCode) -> None:
    """Record that ``place`` qualifies under ``code``, merging with an existing candidate."""
    for candidate in candidates:
        if _same_place(_Place(candidate.district, candidate.state), place):
            if code not in candidate.codes:
                candidate.codes.append(code)
            if not candidate.state and place.state:
                candidate.state = place.state
            return
    candidates.append(_Candidate(place.district, place.state, [code]))


def _join(items: list[str]) -> str:
    """Join as 'a', 'a and b' or 'a, b and c'."""
    if len(items) <= 1:
        return "".join(items)
    return f"{', '.join(items[:-1])} and {items[-1]}"


def _party_label(index: int, total: int) -> str:
    if total == 1:
        return _SELLER_MISSING
    return f"the district of opposite party {index}"


def _higher_tier(case: Case, jurisdiction: JurisdictionConfig) -> Tier | None:
    """Return the tier if the amount paid is known to be above District level."""
    paid = case.purchase.consideration_paid
    if paid.status is not FieldStatus.PROVIDED or paid.value is None:
        return None
    tier = determine_tier(paid.value, jurisdiction).tier
    return None if tier is Tier.DISTRICT else tier


def check_territorial_jurisdiction(
    case: Case,
    config: TerritorialConfig,
    jurisdiction: JurisdictionConfig | None = None,
) -> RuleResult:
    """List the districts whose District Commission could hear the complaint.

    Args:
        case: The structured case; uses the complainant's and opposite parties'
            district and state, and ``case.purchase.district`` / ``state``.
        config: Section 34(2) criteria and legal pointers from ``territorial.yaml``.
        jurisdiction: Tier bands. When given and the amount paid is above the
            District level, no districts are listed.

    Returns:
        ``OK`` / ``CANDIDATES_FOUND`` with the candidate districts in ``evidence``
        (``candidate_1``, ``candidate_1_criteria``, ``candidate_1_needs_permission``,
        ... and ``candidate_count``), or ``NEEDS_REVIEW`` /
        ``MISSING_LOCATION_DETAILS`` when no place is known, or ``NEEDS_REVIEW`` /
        ``HIGHER_TIER_NOT_COVERED`` for a State or National level case.
        ``next_actions`` is left empty for the engine.
    """
    tier = _higher_tier(case, jurisdiction) if jurisdiction is not None else None
    if tier is not None:
        name = tier.value.title()
        return RuleResult(
            rule=RULE_NAME,
            status=Status.NEEDS_REVIEW,
            reason_code=HIGHER_TIER_NOT_COVERED,
            message=(
                f"Based on the amount you paid, this case is for the {name} Commission. We "
                "only check where a District Commission complaint can be filed, so we have "
                f"not worked out which {name} Commission location applies to you."
            ),
            evidence={"tier": tier.value},
            legal_basis=config.legal_basis[:1],
        )

    candidates: list[_Candidate] = []
    missing: list[str] = []

    complainant = _place(case.complainant.district, case.complainant.state)
    if complainant is None:
        missing.append(_COMPLAINANT_MISSING)
    else:
        _add(candidates, complainant, CriterionCode.COMPLAINANT)

    purchase = _place(case.purchase.district, case.purchase.state)
    if purchase is None:
        missing.append(_PURCHASE_MISSING)
    else:
        _add(candidates, purchase, CriterionCode.CAUSE_OF_ACTION)

    parties = case.opposite_parties
    party_places = [_place(party.district, party.state) for party in parties]
    if not parties:
        missing.append(_SELLER_MISSING)
    for index, place in enumerate(party_places, start=1):
        if place is None:
            missing.append(_party_label(index, len(parties)))
    known = [place for place in party_places if place is not None]

    if len(parties) == 1 and known:
        _add(candidates, known[0], CriterionCode.ALL_OPPOSITE_PARTIES)
    elif len(parties) > 1:
        everyone_known = len(known) == len(parties)
        if everyone_known and all(_same_place(known[0], place) for place in known[1:]):
            _add(candidates, known[0], CriterionCode.ALL_OPPOSITE_PARTIES)
        else:
            for place in known:
                _add(candidates, place, CriterionCode.ANY_OPPOSITE_PARTY_WITH_PERMISSION)

    for candidate in candidates:
        candidate.codes.sort(key=_CODE_ORDER.index)

    evidence: dict[str, EvidenceValue] = {"candidate_count": len(candidates)}
    clauses_by_candidate: list[list[str]] = []
    for number, candidate in enumerate(candidates, start=1):
        clauses = [config.criterion(code).clause for code in candidate.codes]
        clauses_by_candidate.append(clauses)
        evidence[f"candidate_{number}"] = candidate.name
        evidence[f"candidate_{number}_criteria"] = "; ".join(clauses)
        evidence[f"candidate_{number}_needs_permission"] = candidate.needs_permission
    if missing:
        evidence["missing_details"] = "; ".join(missing)

    if not candidates:
        evidence[FOLLOW_UP_QUESTION_KEY] = "Which district and state do you live or work in?"
        return RuleResult(
            rule=RULE_NAME,
            status=Status.NEEDS_REVIEW,
            reason_code=MISSING_LOCATION_DETAILS,
            message=(
                "We cannot yet list the districts where a complaint can be filed, because we do "
                "not know where you live or work, where the purchase took place, or where the "
                "seller or company is based. We need at least one of these."
            ),
            evidence=evidence,
            legal_basis=config.legal_basis,
        )

    listing = "; ".join(
        f"{candidate.name} ({', '.join(clauses)})"
        for candidate, clauses in zip(candidates, clauses_by_candidate, strict=True)
    )
    message = (
        "A complaint to the District Commission can be filed in a district that has one of "
        f"the connections the Act lists. From what you told us, these districts qualify: {listing}."
    )
    permission_names = [candidate.name for candidate in candidates if candidate.needs_permission]
    if permission_names:
        message += (
            f" For {_join(permission_names)}, the Act requires the District Commission's "
            "permission."
        )
    message += " This is a list of options, not a decision about where you must file."
    if missing:
        message += f" Telling us {_join(missing)} may add more options."

    used_codes = [code for code in _CODE_ORDER if any(code in c.codes for c in candidates)]
    criteria_basis = tuple(
        f"{config.criterion(code).clause}: {config.criterion(code).text}" for code in used_codes
    )
    return RuleResult(
        rule=RULE_NAME,
        status=Status.OK,
        reason_code=CANDIDATES_FOUND,
        message=message,
        evidence=evidence,
        legal_basis=config.legal_basis + criteria_basis,
    )