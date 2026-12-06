"""Case schema for Pukar (build plan, Appendix A).

Every individual fact is wrapped in ``Tracked`` so that we always know:
  * whether it was PROVIDED, MISSING or UNCERTAIN (drives follow-up questions),
  * where in the transcript it came from (``source_span``),
  * how confident the extractor was (``confidence``).

Rules:
  * Money is ``Decimal`` only. Floats are rejected at the schema boundary.
  * Dates are ``datetime.date``.
  * Nothing in this module reads the clock; ``reference_date`` and
    ``created_at`` must be supplied by the caller.

Deviation from Appendix A (approved as a small, backward-compatible addition):
``Purchase`` has optional ``district`` and ``state`` (where the purchase took
place), because the territorial-jurisdiction rule needs a place for the
"cause of action arose" criterion.
"""

from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Final, Generic, Literal, Self, TypeVar

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from pukar.schema.common import DefectType, FieldStatus, Purpose, Relief

# Languages the pipeline accepts. Add an entry here to support a new language.
SUPPORTED_LANGUAGES: Final[frozenset[str]] = frozenset({"hi", "en", "hinglish"})

T = TypeVar("T")


def _reject_float(value: object) -> object:
    """Refuse floats for money: binary floats cannot represent rupees exactly."""
    if isinstance(value, float):
        raise ValueError("money must be an int, str or Decimal, never a float")
    return value


Money = Annotated[
    Decimal,
    BeforeValidator(_reject_float),
    Field(ge=0, allow_inf_nan=False),
]


class PukarModel(BaseModel):
    """Base class: unknown keys are errors, assignments are re-validated."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)


_TRACKED_KEYS: Final[frozenset[str]] = frozenset({"value", "status", "source_span", "confidence"})


class Tracked(PukarModel, Generic[T]):
    """A value plus its provenance.

    Accepted input forms:
      * full form : {"value": ..., "status": "PROVIDED", "source_span": [3, 9]}
      * shorthand : a bare value (wrapped as PROVIDED) or None (wrapped as MISSING)
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    value: T | None = None
    status: FieldStatus = FieldStatus.MISSING
    source_span: tuple[int, int] | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)

    @model_validator(mode="before")
    @classmethod
    def _coerce_shorthand(cls, data: Any) -> Any:
        if isinstance(data, BaseModel):
            return data
        if isinstance(data, Mapping) and (not data or _TRACKED_KEYS & set(data)):
            return data
        if data is None:
            return {"value": None, "status": FieldStatus.MISSING}
        return {"value": data, "status": FieldStatus.PROVIDED}

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        if self.status is FieldStatus.PROVIDED and self.value is None:
            raise ValueError("a PROVIDED field must carry a value")
        if self.status is FieldStatus.MISSING and self.value is not None:
            raise ValueError("a MISSING field must not carry a value")
        if self.source_span is not None:
            start, end = self.source_span
            if start < 0 or end < start:
                raise ValueError("source_span must satisfy 0 <= start <= end")
        return self

    @classmethod
    def of(
        cls,
        value: T,
        *,
        source_span: tuple[int, int] | None = None,
        confidence: float | None = None,
    ) -> Self:
        """Build a PROVIDED field."""
        return cls(
            value=value,
            status=FieldStatus.PROVIDED,
            source_span=source_span,
            confidence=confidence,
        )

    @classmethod
    def uncertain(
        cls,
        value: T | None = None,
        *,
        source_span: tuple[int, int] | None = None,
        confidence: float | None = None,
    ) -> Self:
        """Build an UNCERTAIN field (said, but ambiguous; needs confirmation)."""
        return cls(
            value=value,
            status=FieldStatus.UNCERTAIN,
            source_span=source_span,
            confidence=confidence,
        )

    @property
    def is_provided(self) -> bool:
        return self.status is FieldStatus.PROVIDED


PartyRole = Literal["manufacturer", "seller", "service_provider", "airline", "builder"]

# Short aliases keep the models below readable.
TStr = Tracked[str]
TInt = Tracked[int]
TBool = Tracked[bool]
TDate = Tracked[date]
TMoney = Tracked[Money]
TStrList = Tracked[list[str]]
TPurpose = Tracked[Purpose]
TDefectType = Tracked[DefectType]
TRelief = Tracked[Relief]
TPartyRole = Tracked[PartyRole]


class CaseMeta(PukarModel):
    """System-level data about the case (not extracted from speech)."""

    case_id: str = Field(min_length=1)
    language: str
    reference_date: date
    created_at: datetime
    needs_human_review: bool = False
    review_reasons: list[str] = Field(default_factory=list)

    @field_validator("language")
    @classmethod
    def _check_language(cls, value: str) -> str:
        if value not in SUPPORTED_LANGUAGES:
            raise ValueError(
                f"unsupported language {value!r}; expected one of {sorted(SUPPORTED_LANGUAGES)}"
            )
        return value


class Complainant(PukarModel):
    name: TStr = Field(default_factory=TStr)
    address: TStr = Field(default_factory=TStr)
    district: TStr = Field(default_factory=TStr)
    state: TStr = Field(default_factory=TStr)
    phone: TStr = Field(default_factory=TStr)  # optional
    email: TStr = Field(default_factory=TStr)  # optional


class OppositeParty(PukarModel):
    name: TStr = Field(default_factory=TStr)
    role: TPartyRole = Field(default_factory=TPartyRole)
    address: TStr = Field(default_factory=TStr)
    district: TStr = Field(default_factory=TStr)
    state: TStr = Field(default_factory=TStr)
    grievance_officer_contact: TStr = Field(default_factory=TStr)


class ProductOrService(PukarModel):
    category: TStr = Field(default_factory=TStr)
    description: TStr = Field(default_factory=TStr)
    brand: TStr = Field(default_factory=TStr)
    model: TStr = Field(default_factory=TStr)
    serial_or_booking_ref: TStr = Field(default_factory=TStr)


class Purchase(PukarModel):
    date: TDate = Field(default_factory=TDate)
    mode: TStr = Field(default_factory=TStr)
    invoice_no: TStr = Field(default_factory=TStr)
    consideration_paid: TMoney = Field(default_factory=TMoney)
    seller: TStr = Field(default_factory=TStr)
    # Where the purchase or booking took place. Used only as a *candidate* place
    # where the cause of action may have arisen in part; whether it did is a
    # legal question for a professional.
    district: TStr = Field(default_factory=TStr)
    state: TStr = Field(default_factory=TStr)


class Warranty(PukarModel):
    months: TInt = Field(default_factory=TInt)
    start_date: TDate = Field(default_factory=TDate)
    terms_available: TBool = Field(default_factory=TBool)


class DefectOrDeficiency(PukarModel):
    description: TStr = Field(default_factory=TStr)
    defect_type: TDefectType = Field(default_factory=TDefectType)
    first_noticed_date: TDate = Field(default_factory=TDate)
    ongoing: TBool = Field(default_factory=TBool)


class PriorComplaint(PukarModel):
    date: TDate = Field(default_factory=TDate)
    channel: TStr = Field(default_factory=TStr)
    complaint_id: TStr = Field(default_factory=TStr)
    response_summary: TStr = Field(default_factory=TStr)
    response_date: TDate = Field(default_factory=TDate)


class RefusalOrInaction(PukarModel):
    date: TDate = Field(default_factory=TDate)
    description: TStr = Field(default_factory=TStr)


class ReliefSought(PukarModel):
    """One relief item; a user may ask for several (refund plus compensation)."""

    type: TRelief = Field(default_factory=TRelief)
    amount: TMoney = Field(default_factory=TMoney)
    notes: TStr = Field(default_factory=TStr)


class CaseContext(PukarModel):
    purpose: TPurpose = Field(default_factory=TPurpose)
    bought_for_resale: TBool = Field(default_factory=TBool)
    used_for_livelihood: TBool = Field(default_factory=TBool)
    other_proceedings: TBool = Field(default_factory=TBool)
    documents_available: TStrList = Field(default_factory=TStrList)


class Case(PukarModel):
    """The structured case that flows through the whole Pukar pipeline."""

    meta: CaseMeta
    complainant: Complainant = Field(default_factory=Complainant)
    opposite_parties: list[OppositeParty] = Field(default_factory=list)
    product_or_service: ProductOrService = Field(default_factory=ProductOrService)
    purchase: Purchase = Field(default_factory=Purchase)
    warranty: Warranty = Field(default_factory=Warranty)
    defect_or_deficiency: DefectOrDeficiency = Field(default_factory=DefectOrDeficiency)
    prior_complaints: list[PriorComplaint] = Field(default_factory=list)
    refusal_or_inaction: RefusalOrInaction = Field(default_factory=RefusalOrInaction)
    relief_sought: list[ReliefSought] = Field(default_factory=list)
    context: CaseContext = Field(default_factory=CaseContext)
