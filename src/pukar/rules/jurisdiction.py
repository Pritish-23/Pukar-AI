"""Pecuniary jurisdiction: which Commission level hears the complaint.

Legal basis: the Consumer Protection (Jurisdiction of the District Commission,
the State Commission and the National Commission) Rules, 2021. The tier is
decided by the value of goods or services paid as CONSIDERATION, not by the
amount claimed. Thresholds and their legal pointers come from
``config/legal/jurisdiction.yaml`` via the typed loader; nothing is hardcoded.

Band convention (from the config): a tier covers amounts above ``min_exclusive``
and up to ``max_inclusive``, so exactly the District limit is still District.

All money is ``Decimal``. This module reads no files, never reads the clock and
prints nothing.
"""

from decimal import Decimal
from typing import Final

from pukar.config_loader import JurisdictionConfig, TierBand
from pukar.rules.types import EvidenceValue, RuleResult
from pukar.schema.case import Case
from pukar.schema.common import FieldStatus, Status, Tier

RULE_NAME: Final = "pecuniary_jurisdiction"

TIER_DISTRICT: Final = "TIER_DISTRICT"
TIER_STATE: Final = "TIER_STATE"
TIER_NATIONAL: Final = "TIER_NATIONAL"
MISSING_CONSIDERATION_PAID: Final = "MISSING_CONSIDERATION_PAID"

_REASON_BY_TIER: Final[dict[Tier, str]] = {
    Tier.DISTRICT: TIER_DISTRICT,
    Tier.STATE: TIER_STATE,
    Tier.NATIONAL: TIER_NATIONAL,
}

# Every STATUS/REASON_CODE this rule can return (used by the actions.yaml
# coverage test in Step 1.14).
TIER_RESULT_KEYS: Final[tuple[str, ...]] = (
    f"{Status.OK.value}/{TIER_DISTRICT}",
    f"{Status.OK.value}/{TIER_STATE}",
    f"{Status.OK.value}/{TIER_NATIONAL}",
    f"{Status.NEEDS_REVIEW.value}/{MISSING_CONSIDERATION_PAID}",
)

_PAISA: Final = Decimal("0.01")


def format_rupees(amount: Decimal) -> str:
    """Format an amount with Indian digit grouping, e.g. ``50,00,000``.

    Whole-rupee amounts are shown without decimals; otherwise two decimals.
    """
    quantized = amount.quantize(_PAISA)
    whole, _, paise = f"{quantized:.2f}".partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups: list[str] = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join([*groups, tail])
    return whole if paise == "00" else f"{whole}.{paise}"


def _band_contains(band: TierBand, amount: Decimal) -> bool:
    above_lower = band.min_exclusive is None or amount > band.min_exclusive
    within_upper = band.max_inclusive is None or amount <= band.max_inclusive
    return above_lower and within_upper


def determine_tier(amount: Decimal, config: JurisdictionConfig) -> TierBand:
    """Return the config band that contains ``amount``.

    The loader guarantees the bands are contiguous, so exactly one matches.
    Raises ``ValueError`` if none does (a corrupted config).
    """
    for band in config.tiers:
        if _band_contains(band, amount):
            return band
    raise ValueError(f"no tier band matches amount {amount}; jurisdiction config is inconsistent")


def _range_text(band: TierBand) -> str:
    if band.min_exclusive is None and band.max_inclusive is not None:
        return f"up to Rs {format_rupees(band.max_inclusive)}"
    if band.min_exclusive is not None and band.max_inclusive is not None:
        return (
            f"above Rs {format_rupees(band.min_exclusive)} "
            f"and up to Rs {format_rupees(band.max_inclusive)}"
        )
    if band.min_exclusive is not None:
        return f"above Rs {format_rupees(band.min_exclusive)}"
    return "any amount"


def check_pecuniary_jurisdiction(case: Case, config: JurisdictionConfig) -> RuleResult:
    """Decide the Commission tier from the consideration paid.

    Args:
        case: The structured case; uses ``case.purchase.consideration_paid``.
        config: Tier bands and legal pointers from ``jurisdiction.yaml``.

    Returns:
        ``OK`` with reason ``TIER_DISTRICT`` / ``TIER_STATE`` / ``TIER_NATIONAL``,
        or ``NEEDS_REVIEW`` with ``MISSING_CONSIDERATION_PAID`` when the amount
        paid is missing or unclear. ``next_actions`` is left empty for the engine.
    """
    field = case.purchase.consideration_paid
    amount = field.value if field.status is FieldStatus.PROVIDED else None

    if amount is None:
        return RuleResult(
            rule=RULE_NAME,
            status=Status.NEEDS_REVIEW,
            reason_code=MISSING_CONSIDERATION_PAID,
            message=(
                "The amount you paid for the product or service is missing or unclear. "
                "The Commission level is decided by the amount paid, so please tell us "
                "how much you paid."
            ),
            evidence={"consideration_paid_status": field.status.value},
            legal_basis=(config.rule_name,),
        )

    band = determine_tier(amount, config)
    evidence: dict[str, EvidenceValue] = {
        "consideration_paid": amount,
        "tier": band.tier,
        "tier_rule": band.rule,
    }
    if band.min_exclusive is not None:
        evidence["lower_bound_exclusive"] = band.min_exclusive
    if band.max_inclusive is not None:
        evidence["upper_bound_inclusive"] = band.max_inclusive

    return RuleResult(
        rule=RULE_NAME,
        status=Status.OK,
        reason_code=_REASON_BY_TIER[band.tier],
        message=(
            f"Based on the amount you paid (Rs {format_rupees(amount)}), this falls under the "
            f"{band.tier.value.title()} Commission, which hears matters where the amount paid "
            f"is {_range_text(band)}. The level is decided by the amount paid, not by the "
            "compensation you ask for."
        ),
        evidence=evidence,
        legal_basis=(config.rule_name, f"{band.rule}: {band.statutory_basis}"),
    )
