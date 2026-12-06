"""Typed loader for the versioned legal configuration in ``config/legal/``.

Every legal constant lives in a YAML file with ``version``, ``source_url`` and
``verified_on``. This module is the only code that reads those files. It
returns immutable, validated objects and fails loudly (``LegalConfigError``)
on anything missing, malformed, inconsistent or, when requested, stale.

The loaders never read the clock: callers that want a staleness check inject
``as_of`` themselves.
"""

import os
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Final, Self, TypeVar

import yaml
from pydantic import ConfigDict, Field, ValidationError, field_validator, model_validator

from pukar.schema.case import Money, PukarModel
from pukar.schema.common import Tier

CONFIG_DIR_ENV_VAR: Final = "PUKAR_CONFIG_DIR"
LEGAL_SUBDIR: Final = "legal"
JURISDICTION_FILE: Final = "jurisdiction.yaml"
FEES_FILE: Final = "fees.yaml"
LIMITATION_FILE: Final = "limitation.yaml"
CONSUMER_STATUS_FILE: Final = "consumer_status.yaml"
TERRITORIAL_FILE: Final = "territorial.yaml"

# A legal config older than this (relative to the injected ``as_of`` date) is
# treated as stale. Project decision; adjust in docs/DECISIONS.md if changed.
DEFAULT_MAX_AGE_DAYS: Final = 365

EXPECTED_TIER_ORDER: Final = (Tier.DISTRICT, Tier.STATE, Tier.NATIONAL)


class CriterionCode(StrEnum):
    """The four ways a District Commission can have territorial jurisdiction.

    Order matches Section 34(2)(a) to (d) of the Consumer Protection Act, 2019.
    """

    ALL_OPPOSITE_PARTIES = "ALL_OPPOSITE_PARTIES"
    ANY_OPPOSITE_PARTY_WITH_PERMISSION = "ANY_OPPOSITE_PARTY_WITH_PERMISSION"
    CAUSE_OF_ACTION = "CAUSE_OF_ACTION"
    COMPLAINANT = "COMPLAINANT"


EXPECTED_CRITERION_ORDER: Final = tuple(CriterionCode)


class LegalConfigError(Exception):
    """A legal config file is missing, malformed, inconsistent or unusable."""


class StaleConfigError(LegalConfigError):
    """A legal config was last verified too long ago."""


class LegalConfigModel(PukarModel):
    """Base for config models: unknown keys rejected, instances immutable."""

    model_config = ConfigDict(frozen=True)


class LegalMetadata(LegalConfigModel):
    """Fields every legal config file must carry."""

    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    source_url: str = Field(min_length=1)
    verified_on: date
    rule_name: str = Field(min_length=1)
    basis: str = Field(min_length=1)
    verification_notes: str = Field(min_length=1)

    @field_validator("source_url")
    @classmethod
    def _source_url_is_https(cls, value: str) -> str:
        if not value.startswith("https://"):
            raise ValueError("source_url must start with https://")
        return value


class StatutoryPointerConfig(LegalMetadata):
    """Legal metadata plus the statutory pointers attached to a rule's results."""

    legal_basis: tuple[str, ...] = Field(min_length=1)

    @field_validator("legal_basis")
    @classmethod
    def _legal_basis_not_blank(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not item.strip() for item in value):
            raise ValueError("legal_basis entries must not be blank")
        return value


def _check_contiguous(bounds: Sequence[tuple[Decimal | None, Decimal | None]], label: str) -> None:
    """Check (min_exclusive, max_inclusive) bands cover the line with no gaps."""
    if not bounds:
        raise ValueError(f"{label}: no bands defined")
    if bounds[0][0] is not None:
        raise ValueError(f"{label}: first band must have no lower bound")
    if bounds[-1][1] is not None:
        raise ValueError(f"{label}: last band must have no upper bound")
    for position, ((_, upper), (lower, _)) in enumerate(
        zip(bounds, bounds[1:], strict=False), start=1
    ):
        if upper is None or lower is None or upper != lower:
            raise ValueError(f"{label}: gap or overlap between band {position} and {position + 1}")


class TierBand(LegalConfigModel):
    """One pecuniary tier: above ``min_exclusive`` and up to ``max_inclusive``."""

    tier: Tier
    rule: str = Field(min_length=1)
    statutory_basis: str = Field(min_length=1)
    min_exclusive: Money | None = None
    max_inclusive: Money | None = None

    @model_validator(mode="after")
    def _bounds_ordered(self) -> Self:
        low, high = self.min_exclusive, self.max_inclusive
        if low is not None and high is not None and low >= high:
            raise ValueError(f"{self.tier}: min_exclusive must be below max_inclusive")
        return self


class SupersededJurisdiction(LegalConfigModel):
    """Outdated limits kept on record so nobody reintroduces them."""

    description: str = Field(min_length=1)
    district_max_inclusive: Money
    state_max_inclusive: Money
    superseded_by: str = Field(min_length=1)


class JurisdictionConfig(LegalMetadata):
    """Contents of ``config/legal/jurisdiction.yaml``."""

    notified_on: date
    currency: str = Field(min_length=1)
    tiers: tuple[TierBand, ...]
    superseded: tuple[SupersededJurisdiction, ...] = ()

    @model_validator(mode="after")
    def _tiers_are_valid(self) -> Self:
        if tuple(band.tier for band in self.tiers) != EXPECTED_TIER_ORDER:
            raise ValueError("tiers must be exactly DISTRICT, STATE, NATIONAL in order")
        _check_contiguous(
            [(band.min_exclusive, band.max_inclusive) for band in self.tiers],
            "tiers",
        )
        return self


class FeeSlab(LegalConfigModel):
    """One fee row: above ``min_exclusive`` and up to ``max_inclusive``."""

    sl_no: int = Field(ge=1)
    min_exclusive: Money | None = None
    max_inclusive: Money | None = None
    fee: Money

    @model_validator(mode="after")
    def _bounds_ordered(self) -> Self:
        low, high = self.min_exclusive, self.max_inclusive
        if low is not None and high is not None and low >= high:
            raise ValueError(f"Sl. {self.sl_no}: min_exclusive must be below max_inclusive")
        return self


class FeesConfig(LegalMetadata):
    """Contents of ``config/legal/fees.yaml``."""

    notified_on: date
    currency: str = Field(min_length=1)
    notification: str = Field(min_length=1)
    slabs: tuple[FeeSlab, ...]

    @model_validator(mode="after")
    def _slabs_are_valid(self) -> Self:
        if [slab.sl_no for slab in self.slabs] != list(range(1, len(self.slabs) + 1)):
            raise ValueError("slabs: sl_no must run 1, 2, 3, ... in order")
        _check_contiguous(
            [(slab.min_exclusive, slab.max_inclusive) for slab in self.slabs],
            "slabs",
        )
        return self


class LimitationConfig(StatutoryPointerConfig):
    """Contents of ``config/legal/limitation.yaml``."""

    period_years: int = Field(ge=1)


class ConsumerStatusConfig(StatutoryPointerConfig):
    """Contents of ``config/legal/consumer_status.yaml`` (pointers only)."""


class TerritorialCriterion(LegalConfigModel):
    """One statutory connection that can give a District Commission jurisdiction."""

    code: CriterionCode
    clause: str = Field(min_length=1)
    text: str = Field(min_length=1)


class TerritorialConfig(StatutoryPointerConfig):
    """Contents of ``config/legal/territorial.yaml`` (Section 34(2) criteria)."""

    criteria: tuple[TerritorialCriterion, ...]

    @model_validator(mode="after")
    def _criteria_are_complete(self) -> Self:
        if tuple(item.code for item in self.criteria) != EXPECTED_CRITERION_ORDER:
            expected = ", ".join(code.value for code in EXPECTED_CRITERION_ORDER)
            raise ValueError(
                f"criteria must be exactly these codes, once each, in order: {expected}"
            )
        return self

    def criterion(self, code: CriterionCode) -> TerritorialCriterion:
        """Return the criterion with the given code."""
        for item in self.criteria:
            if item.code is code:
                return item
        raise LegalConfigError(f"territorial config has no criterion {code.value}")


def check_freshness(
    config: LegalMetadata,
    *,
    as_of: date,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
    name: str = "legal config",
) -> None:
    """Raise ``StaleConfigError`` if ``verified_on`` is too old at ``as_of``."""
    age_days = (as_of - config.verified_on).days
    if age_days > max_age_days:
        raise StaleConfigError(
            f"{name} was last verified on {config.verified_on} "
            f"({age_days} days before {as_of}); the limit is {max_age_days} days. "
            "Re-verify against the official source and update verified_on."
        )


def default_config_dir() -> Path:
    """Return the ``config/`` directory (env override, else the repo root)."""
    override = os.environ.get(CONFIG_DIR_ENV_VAR)
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[2] / "config"


M = TypeVar("M", bound=LegalMetadata)


def _load_legal_file(
    model: type[M],
    filename: str,
    config_dir: Path | None,
    as_of: date | None,
    max_age_days: int,
) -> M:
    base = config_dir if config_dir is not None else default_config_dir()
    path = base / LEGAL_SUBDIR / filename
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise LegalConfigError(f"cannot read legal config {path}: {exc}") from exc
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise LegalConfigError(f"malformed YAML in {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise LegalConfigError(f"{path} must contain a YAML mapping at the top level")
    try:
        config = model.model_validate(raw)
    except ValidationError as exc:
        raise LegalConfigError(f"invalid legal config {path}:\n{exc}") from exc
    if as_of is not None:
        check_freshness(config, as_of=as_of, max_age_days=max_age_days, name=filename)
    return config


def load_jurisdiction(
    config_dir: Path | None = None,
    *,
    as_of: date | None = None,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
) -> JurisdictionConfig:
    """Load and validate ``jurisdiction.yaml`` (pecuniary tier thresholds).

    ``config_dir`` is the ``config`` folder that contains ``legal/``.
    Pass ``as_of`` to also enforce freshness.
    """
    return _load_legal_file(JurisdictionConfig, JURISDICTION_FILE, config_dir, as_of, max_age_days)


def load_fees(
    config_dir: Path | None = None,
    *,
    as_of: date | None = None,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
) -> FeesConfig:
    """Load and validate ``fees.yaml`` (complaint fee slabs).

    ``config_dir`` is the ``config`` folder that contains ``legal/``.
    Pass ``as_of`` to also enforce freshness.
    """
    return _load_legal_file(FeesConfig, FEES_FILE, config_dir, as_of, max_age_days)


def load_limitation(
    config_dir: Path | None = None,
    *,
    as_of: date | None = None,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
) -> LimitationConfig:
    """Load and validate ``limitation.yaml`` (limitation period and legal basis).

    ``config_dir`` is the ``config`` folder that contains ``legal/``.
    Pass ``as_of`` to also enforce freshness.
    """
    return _load_legal_file(LimitationConfig, LIMITATION_FILE, config_dir, as_of, max_age_days)


def load_consumer_status(
    config_dir: Path | None = None,
    *,
    as_of: date | None = None,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
) -> ConsumerStatusConfig:
    """Load and validate ``consumer_status.yaml`` (Section 2(7) legal pointers).

    ``config_dir`` is the ``config`` folder that contains ``legal/``.
    Pass ``as_of`` to also enforce freshness.
    """
    return _load_legal_file(
        ConsumerStatusConfig, CONSUMER_STATUS_FILE, config_dir, as_of, max_age_days
    )


def load_territorial(
    config_dir: Path | None = None,
    *,
    as_of: date | None = None,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
) -> TerritorialConfig:
    """Load and validate ``territorial.yaml`` (Section 34(2) criteria).

    ``config_dir`` is the ``config`` folder that contains ``legal/``.
    Pass ``as_of`` to also enforce freshness.
    """
    return _load_legal_file(TerritorialConfig, TERRITORIAL_FILE, config_dir, as_of, max_age_days)
