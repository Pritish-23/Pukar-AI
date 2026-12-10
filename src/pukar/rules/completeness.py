"""Completeness check (build plan, section 3.3).

Two questions: which mandatory details are still missing, and which supporting
documents has the user not mentioned having? This is the tool's own drafting
requirement, NOT a statutory test, and it checks that details were GIVEN, not
that they are correct (the consistency rule does that).

Only PROVIDED values count. A MISSING field means "ask for it"; an UNCERTAIN
field means "please confirm"; a PROVIDED text field that is blank counts as
MISSING. A document question that was never answered is not the same as the user
having no documents: that case asks a question instead of listing missing items.

``find_missing_fields`` and ``check_documents`` are public so the voice slot
manager (Phase 8) can reuse them. This module reads no files, never reads the
clock and prints nothing.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Final, NamedTuple

from pukar.rules.consumer_status import FOLLOW_UP_QUESTION_KEY
from pukar.rules.types import EvidenceValue, RuleResult
from pukar.schema.case import Case, Tracked
from pukar.schema.common import FieldStatus, Status

RULE_NAME: Final = "completeness"

COMPLETE: Final = "COMPLETE"
MISSING_MANDATORY_FIELDS: Final = "MISSING_MANDATORY_FIELDS"
DOCUMENTS_NOT_ASKED: Final = "DOCUMENTS_NOT_ASKED"
MISSING_DOCUMENTS: Final = "MISSING_DOCUMENTS"

# Every STATUS/REASON_CODE this rule can return (used by the actions.yaml
# coverage test in Step 1.14).
COMPLETENESS_RESULT_KEYS: Final[tuple[str, ...]] = (
    f"{Status.OK.value}/{COMPLETE}",
    f"{Status.NEEDS_REVIEW.value}/{MISSING_MANDATORY_FIELDS}",
    f"{Status.NEEDS_REVIEW.value}/{DOCUMENTS_NOT_ASKED}",
    f"{Status.FLAGGED.value}/{MISSING_DOCUMENTS}",
)

LEGAL_BASIS_NOTE: Final = (
    "Drafting-completeness check of this tool, not a statutory test. Which documents the "
    "Commission or the filing portal requires is covered in the filing guide after "
    "verification."
)

RELIEF_LABEL: Final = "what you want (a refund, replacement, repair or compensation)"
PARTIES_LABEL: Final = "who you are complaining about (the seller or company)"

DOC_INVOICE: Final = "invoice"
DOC_WARRANTY_CARD: Final = "warranty_card"
DOC_COMPLAINT_RECORDS: Final = "complaint_records"


@dataclass(frozen=True)
class _FieldSpec:
    path: str
    label: str
    get: Callable[[Case], Tracked[Any]]


# Mandatory details, in priority order (the voice agent asks in this order).
_COMPLAINANT_FIELDS: Final[tuple[_FieldSpec, ...]] = (
    _FieldSpec("complainant.name", "your name", lambda c: c.complainant.name),
    _FieldSpec("complainant.address", "your address", lambda c: c.complainant.address),
    _FieldSpec(
        "complainant.district", "the district where you live", lambda c: c.complainant.district
    ),
)
_CASE_FIELDS: Final[tuple[_FieldSpec, ...]] = (
    _FieldSpec(
        "product_or_service.description",
        "what you bought or the service you used",
        lambda c: c.product_or_service.description,
    ),
    _FieldSpec("purchase.date", "the purchase date", lambda c: c.purchase.date),
    _FieldSpec(
        "purchase.consideration_paid",
        "the amount you paid",
        lambda c: c.purchase.consideration_paid,
    ),
    _FieldSpec(
        "defect_or_deficiency.description",
        "what went wrong",
        lambda c: c.defect_or_deficiency.description,
    ),
    _FieldSpec(
        "defect_or_deficiency.first_noticed_date",
        "the date you first noticed the problem",
        lambda c: c.defect_or_deficiency.first_noticed_date,
    ),
)


class MissingField(NamedTuple):
    """A mandatory detail that is missing (ask for it) or uncertain (confirm it)."""

    path: str
    label: str
    status: FieldStatus


class DocumentSpec(NamedTuple):
    key: str
    label: str


DOCUMENT_INVOICE: Final = DocumentSpec(DOC_INVOICE, "the invoice or bill")
DOCUMENT_WARRANTY_CARD: Final = DocumentSpec(DOC_WARRANTY_CARD, "the warranty card")
DOCUMENT_COMPLAINT_RECORDS: Final = DocumentSpec(
    DOC_COMPLAINT_RECORDS, "records of your earlier complaints"
)


class DocumentCheck(NamedTuple):
    """Documents we expect, whether the user was asked, and which were not listed."""

    expected: tuple[DocumentSpec, ...]
    asked: bool
    missing: tuple[DocumentSpec, ...]


def _state(field: Tracked[Any]) -> FieldStatus:
    """Effective status: a PROVIDED value that is None or blank text counts as MISSING."""
    if field.status is FieldStatus.PROVIDED:
        value = field.value
        if value is None or (isinstance(value, str) and not value.strip()):
            return FieldStatus.MISSING
        return FieldStatus.PROVIDED
    return field.status


def _check(path: str, label: str, field: Tracked[Any]) -> MissingField | None:
    state = _state(field)
    return None if state is FieldStatus.PROVIDED else MissingField(path, label, state)


def _party_labels(index: int, total: int) -> tuple[str, str]:
    if total == 1:
        return "the name of the seller or company", "the address of the seller or company"
    return f"the name of opposite party {index}", f"the address of opposite party {index}"


def _relief_gap(case: Case) -> MissingField | None:
    reliefs = case.relief_sought
    if not reliefs:
        return MissingField("relief_sought", RELIEF_LABEL, FieldStatus.MISSING)
    states = [_state(item.type) for item in reliefs]
    if FieldStatus.PROVIDED in states:
        return None
    status = FieldStatus.UNCERTAIN if FieldStatus.UNCERTAIN in states else FieldStatus.MISSING
    return MissingField("relief_sought[1].type", RELIEF_LABEL, status)


def find_missing_fields(case: Case) -> list[MissingField]:
    """Return mandatory details that are missing or uncertain, in priority order."""
    gaps: list[MissingField | None] = []
    gaps.extend(_check(spec.path, spec.label, spec.get(case)) for spec in _COMPLAINANT_FIELDS)

    parties = case.opposite_parties
    if not parties:
        gaps.append(MissingField("opposite_parties", PARTIES_LABEL, FieldStatus.MISSING))
    for index, party in enumerate(parties, start=1):
        name_label, address_label = _party_labels(index, len(parties))
        gaps.append(_check(f"opposite_parties[{index}].name", name_label, party.name))
        gaps.append(_check(f"opposite_parties[{index}].address", address_label, party.address))

    gaps.extend(_check(spec.path, spec.label, spec.get(case)) for spec in _CASE_FIELDS)
    gaps.append(_relief_gap(case))
    return [gap for gap in gaps if gap is not None]


def expected_documents(case: Case) -> tuple[DocumentSpec, ...]:
    """Documents we would expect for this case (invoice always; others when relevant)."""
    expected = [DOCUMENT_INVOICE]
    months = case.warranty.months
    if months.status is FieldStatus.PROVIDED and months.value is not None and months.value > 0:
        expected.append(DOCUMENT_WARRANTY_CARD)
    if case.prior_complaints:
        expected.append(DOCUMENT_COMPLAINT_RECORDS)
    return tuple(expected)


def _normalise_document(name: str) -> str:
    return name.strip().casefold().replace(" ", "_").replace("-", "_")


def check_documents(case: Case) -> DocumentCheck:
    """Compare the documents the user says they have with the ones we expect."""
    expected = expected_documents(case)
    listed = case.context.documents_available
    if listed.status is not FieldStatus.PROVIDED or listed.value is None:
        return DocumentCheck(expected, asked=False, missing=())
    have = {_normalise_document(item) for item in listed.value}
    missing = tuple(spec for spec in expected if spec.key not in have)
    return DocumentCheck(expected, asked=True, missing=missing)


def _join(items: list[str]) -> str:
    """Join as 'a', 'a and b' or 'a, b and c'."""
    if len(items) <= 1:
        return "".join(items)
    return f"{', '.join(items[:-1])} and {items[-1]}"


def _field_question(first: MissingField) -> str:
    if first.status is FieldStatus.UNCERTAIN:
        return f"Please confirm {first.label}."
    return f"Could you tell us {first.label}?"


def check_completeness(case: Case) -> RuleResult:
    """Check that the mandatory details and expected documents are present.

    Args:
        case: The structured case.

    Returns:
        ``NEEDS_REVIEW`` / ``MISSING_MANDATORY_FIELDS`` or ``DOCUMENTS_NOT_ASKED``
        (each with a follow-up question in ``evidence["follow_up_question"]``),
        ``FLAGGED`` / ``MISSING_DOCUMENTS``, or ``OK`` / ``COMPLETE``.
        ``next_actions`` is left empty for the engine to fill from actions.yaml.
    """
    fields = find_missing_fields(case)
    docs = check_documents(case)

    evidence: dict[str, EvidenceValue] = {"missing_field_count": len(fields)}
    for number, item in enumerate(fields, start=1):
        evidence[f"missing_field_{number}"] = item.path
        evidence[f"missing_field_{number}_label"] = item.label
        evidence[f"missing_field_{number}_status"] = item.status.value
    evidence["expected_documents"] = "; ".join(spec.key for spec in docs.expected)
    evidence["documents_asked"] = docs.asked
    if docs.asked:
        evidence["missing_document_count"] = len(docs.missing)
        for number, spec in enumerate(docs.missing, start=1):
            evidence[f"missing_document_{number}"] = spec.key

    def result(status: Status, reason_code: str, message: str) -> RuleResult:
        return RuleResult(
            rule=RULE_NAME,
            status=status,
            reason_code=reason_code,
            message=message,
            evidence=evidence,
            legal_basis=(LEGAL_BASIS_NOTE,),
        )

    if fields:
        needed = [item.label for item in fields if item.status is FieldStatus.MISSING]
        to_confirm = [item.label for item in fields if item.status is FieldStatus.UNCERTAIN]
        parts: list[str] = []
        if needed:
            parts.append(f"To prepare the notice we still need: {_join(needed)}.")
        if to_confirm:
            lead = "Please also confirm" if needed else "Please confirm"
            parts.append(f"{lead}: {_join(to_confirm)}.")
        evidence[FOLLOW_UP_QUESTION_KEY] = _field_question(fields[0])
        return result(Status.NEEDS_REVIEW, MISSING_MANDATORY_FIELDS, " ".join(parts))

    labels = [spec.label for spec in docs.expected]
    if not docs.asked:
        evidence[FOLLOW_UP_QUESTION_KEY] = f"Which of these documents do you have: {_join(labels)}?"
        return result(
            Status.NEEDS_REVIEW,
            DOCUMENTS_NOT_ASKED,
            "We have the details we need for the notice. We have not yet asked which "
            "documents you have. These usually help support a complaint: "
            f"{_join(labels)}.",
        )

    if docs.missing:
        gone = _join([spec.label for spec in docs.missing])
        return result(
            Status.FLAGGED,
            MISSING_DOCUMENTS,
            "We have the details we need for the notice, but these documents are not among "
            f"the ones you said you have: {gone}. You can still prepare the notice; please "
            "try to gather them before you file.",
        )

    return result(
        Status.OK,
        COMPLETE,
        "All the details we need to prepare the notice are present, and you have the usual "
        "documents. This only checks that details were given, not that they are correct.",
    )
