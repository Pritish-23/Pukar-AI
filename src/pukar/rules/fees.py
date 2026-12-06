"""Complaint fee lookup (build plan, section 3.3).

Legal basis: rule 7(2) of the Consumer Protection (Consumer Disputes Redressal
Commissions) Rules, 2020, Table as substituted in 2023. The fee depends on the
value of goods or services paid as CONSIDERATION, not on the amount claimed. The
slabs and their source come from ``config/legal/fees.yaml`` via the typed loader;
nothing is hardcoded.

Band convention (from the config): a slab covers amounts above ``min_exclusive``
and up to ``max_inclusive``, so exactly the top of a slab still belongs to it.

All money is ``Decimal``. This module reads no files, never reads the clock and
prints nothing.
"""

from decimal import Decimal
from typing import Final

from pukar.config_loader import FeesConfig, FeeSlab
from pukar.rules.jurisdiction import MISSING_CONSIDERATION_PAID, format_rupees
from pukar.rules.types import EvidenceValue, RuleResult
from pukar.schema.case import Case
from pukar.schema.common import FieldStatus, Status

RULE_NAME: Final = "complaint_fee"

FEE_PAYABLE: Final = "FEE_PAYABLE"
NO_FEE: Final = "NO_FEE"

# Every STATUS/REASON_CODE this rule can return (used by the actions.yaml
# coverage test in Step 1.14).
FEE_RESULT_KEYS: Final[tuple[str, ...]] = (
    f"{Status.OK.value}/{FEE_PAYABLE}",
    f"{Status.OK.value}/{NO_FEE}",
    f"{Status.NEEDS_REVIEW.value}/{MISSING_CONSIDERATION_PAID}",
)


def _slab_contains(slab: FeeSlab, amount: Decimal) -> bool:
    above_lower = slab.min_exclusive is None or amount > slab.min_exclusive
    within_upper = slab.max_inclusive is None or amount <= slab.max_inclusive
    return above_lower and within_upper


def find_fee_slab(amount: Decimal, config: FeesConfig) -> FeeSlab:
    """Return the config slab that contains ``amount``.

    The loader guarantees the slabs are contiguous, so exactly one matches.
    Raises ``ValueError`` if none does (a corrupted config).
    """
    for slab in config.slabs:
        if _slab_contains(slab, amount):
            return slab
    raise ValueError(f"no fee slab matches amount {amount}; fee config is inconsistent")


def _range_text(slab: FeeSlab) -> str:
    if slab.min_exclusive is None and slab.max_inclusive is not None:
        return f"up to Rs {format_rupees(slab.max_inclusive)}"
    if slab.min_exclusive is not None and slab.max_inclusive is not None:
        return (
            f"above Rs {format_rupees(slab.min_exclusive)} "
            f"and up to Rs {format_rupees(slab.max_inclusive)}"
        )
    if slab.min_exclusive is not None:
        return f"above Rs {format_rupees(slab.min_exclusive)}"
    return "any amount"


def check_complaint_fee(case: Case, config: FeesConfig) -> RuleResult:
    """Look up the complaint fee from the consideration paid.

    Args:
        case: The structured case; uses ``case.purchase.consideration_paid``.
        config: Fee slabs and their source from ``fees.yaml``.

    Returns:
        ``OK`` / ``FEE_PAYABLE`` or ``OK`` / ``NO_FEE`` with the fee in
        ``evidence["fee"]``, or ``NEEDS_REVIEW`` / ``MISSING_CONSIDERATION_PAID``
        when the amount paid is missing or unclear. ``next_actions`` is left empty
        for the engine.
    """
    legal_basis = (config.rule_name, config.notification)
    field = case.purchase.consideration_paid
    amount = field.value if field.status is FieldStatus.PROVIDED else None

    if amount is None:
        return RuleResult(
            rule=RULE_NAME,
            status=Status.NEEDS_REVIEW,
            reason_code=MISSING_CONSIDERATION_PAID,
            message=(
                "The amount you paid for the product or service is missing or unclear. "
                "The complaint fee depends on the amount paid, so please tell us how "
                "much you paid."
            ),
            evidence={"consideration_paid_status": field.status.value},
            legal_basis=legal_basis,
        )

    slab = find_fee_slab(amount, config)
    fee = slab.fee
    evidence: dict[str, EvidenceValue] = {
        "consideration_paid": amount,
        "fee": fee,
        "fee_slab": slab.sl_no,
        "fee_table_version": config.version,
        "fee_table_verified_on": config.verified_on,
    }

    outcome = "shows no fee payable." if fee == 0 else f"shows a fee of Rs {format_rupees(fee)}."
    message = (
        f"For an amount paid of Rs {format_rupees(amount)}, the complaint fee table "
        f"(slab {slab.sl_no}: {_range_text(slab)}) {outcome} "
        "The fee depends on the amount you paid, not on the compensation you ask for. "
        f"This is the table as checked on {config.verified_on:%d %B %Y}; "
        "please confirm the amount shown when you file."
    )
    return RuleResult(
        rule=RULE_NAME,
        status=Status.OK,
        reason_code=NO_FEE if fee == 0 else FEE_PAYABLE,
        message=message,
        evidence=evidence,
        legal_basis=legal_basis,
    )
