"""Shared enumerations for Pukar.

Every module (schema, rules, graph, drafting) imports its vocabulary from here.
This module must not import anything from the rest of the pukar package.

All enums subclass ``StrEnum`` so members behave as plain strings: they
serialise cleanly to JSON/YAML and can be used as keys in
``config/templates/actions.yaml``.

The members below are intake and result categories used by the software.
They are not statutory classifications and carry no legal weight on their own.
"""

from __future__ import annotations

from enum import StrEnum


class FieldStatus(StrEnum):
    """Whether a single extracted value was actually obtained.

    MISSING   -> the user has not said it; the dialogue manager should ask.
    UNCERTAIN -> something was said but is ambiguous (for example a relative
                 date such as "pichhle mahine"); the user should confirm.
    PROVIDED  -> a clear value was extracted.
    """

    PROVIDED = "PROVIDED"
    MISSING = "MISSING"
    UNCERTAIN = "UNCERTAIN"


class Purpose(StrEnum):
    """Why the goods or service were bought (input to the consumer-status rule)."""

    PERSONAL = "PERSONAL"
    COMMERCIAL = "COMMERCIAL"
    LIVELIHOOD = "LIVELIHOOD"  # self-employment to earn a living
    UNKNOWN = "UNKNOWN"  # not yet asked or not answered


class DefectType(StrEnum):
    """Broad intake category of the problem the consumer describes."""

    DEFECTIVE_GOODS = "DEFECTIVE_GOODS"
    DEFICIENCY_IN_SERVICE = "DEFICIENCY_IN_SERVICE"
    DELAY = "DELAY"  # for example builder delay, late delivery
    NON_DELIVERY = "NON_DELIVERY"
    REFUND_NOT_PAID = "REFUND_NOT_PAID"
    OVERCHARGING = "OVERCHARGING"
    MISLEADING_INFORMATION = "MISLEADING_INFORMATION"
    OTHER = "OTHER"
    UNKNOWN = "UNKNOWN"


class Relief(StrEnum):
    """What the consumer is asking for."""

    REPLACEMENT = "REPLACEMENT"
    REFUND = "REFUND"
    REPAIR = "REPAIR"
    COMPENSATION = "COMPENSATION"
    OTHER = "OTHER"


class Tier(StrEnum):
    """Consumer Commission level decided by the pecuniary-jurisdiction rule."""

    DISTRICT = "DISTRICT"
    STATE = "STATE"
    NATIONAL = "NATIONAL"


class Status(StrEnum):
    """Outcome vocabulary shared by every deterministic rule.

    Limitation rule : WITHIN, LIKELY_BARRED, NEEDS_REVIEW
    Other rules     : OK, NEEDS_REVIEW, FLAGGED

    FLAGGED means the rule found something the user or a reviewer should look
    at (for example a refund demand above the amount paid) without claiming a
    legal verdict.
    """

    OK = "OK"
    WITHIN = "WITHIN"
    LIKELY_BARRED = "LIKELY_BARRED"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    FLAGGED = "FLAGGED"
