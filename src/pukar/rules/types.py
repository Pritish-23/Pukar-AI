"""Common result type returned by every deterministic rule.

A rule is a pure function: case data in, ``RuleResult`` out. Rules do not read
files, call the network, read the clock or print. Because rules cannot read
``config/templates/actions.yaml`` themselves, they return ``next_actions``
empty; the rules engine fills them in afterwards with ``with_next_actions``.
"""

from collections.abc import Iterable, Mapping
from datetime import date
from decimal import Decimal
from typing import Any, Final

from pydantic import ConfigDict, Field, field_validator

from pukar.schema.case import PukarModel
from pukar.schema.common import Status

# Reason codes are UPPER_SNAKE_CASE (e.g. AMBIGUOUS_START_DATE). They are the
# second half of the actions.yaml lookup key "STATUS/REASON_CODE".
REASON_CODE_PATTERN: Final = r"^[A-Z][A-Z0-9_]*$"

# Values allowed in ``evidence``. Floats are deliberately absent.
EvidenceValue = str | int | bool | date | Decimal


class RuleResult(PukarModel):
    """Outcome of one deterministic rule.

    Attributes:
        rule: Name of the rule that produced this result (e.g. ``"limitation"``).
        status: Outcome from the shared ``Status`` vocabulary.
        reason_code: Machine-readable reason, UPPER_SNAKE_CASE.
        message: Plain-language explanation for the user.
        evidence: The facts the rule used (dates, amounts, flags) so the
            verdict is traceable.
        legal_basis: Short pointers to the legal source the rule relies on.
        next_actions: Action text for the user; attached by the engine from
            ``actions.yaml`` (empty when a rule first returns).
    """

    model_config = ConfigDict(frozen=True)

    rule: str = Field(min_length=1)
    status: Status
    reason_code: str = Field(pattern=REASON_CODE_PATTERN)
    message: str = Field(min_length=1)
    evidence: dict[str, EvidenceValue] = Field(default_factory=dict)
    legal_basis: tuple[str, ...] = ()
    next_actions: tuple[str, ...] = ()

    @field_validator("evidence", mode="before")
    @classmethod
    def _reject_float_evidence(cls, value: Any) -> Any:
        """Money and other numbers must be Decimal, int or str, never float."""
        if isinstance(value, Mapping):
            for key, item in value.items():
                if isinstance(item, float):
                    raise ValueError(f"evidence {key!r} is a float; use Decimal, int or str")
        return value

    @property
    def key(self) -> str:
        """Lookup key for ``actions.yaml``: ``"STATUS/REASON_CODE"``."""
        return f"{self.status.value}/{self.reason_code}"

    def with_next_actions(self, actions: Iterable[str]) -> "RuleResult":
        """Return a copy of this result with ``next_actions`` set."""
        return self.model_copy(update={"next_actions": tuple(actions)})
