"""Rules engine: run every deterministic rule and collect the results.

The engine adds no legal logic of its own. It runs the rules in a fixed order,
says whether a human should look at the case, and attaches action text when it
is given some. The configs are loaded once, outside the rules, and passed in, so
``run_rules`` reads no files, never reads the clock and prints nothing.

An error inside any rule is deliberately not caught: a report with a check
silently left out would look complete when it is not.
"""

from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Final

from pydantic import ConfigDict

from pukar.config_loader import (
    ConsumerStatusConfig,
    FeesConfig,
    JurisdictionConfig,
    LimitationConfig,
    TerritorialConfig,
    load_consumer_status,
    load_fees,
    load_jurisdiction,
    load_limitation,
    load_territorial,
)
from pukar.rules.completeness import check_completeness
from pukar.rules.consistency import check_consistency
from pukar.rules.consumer_status import FOLLOW_UP_QUESTION_KEY, check_consumer_status
from pukar.rules.fees import check_complaint_fee
from pukar.rules.jurisdiction import check_pecuniary_jurisdiction
from pukar.rules.limitation import check_limitation
from pukar.rules.parallel import check_parallel_proceedings
from pukar.rules.territorial import check_territorial_jurisdiction
from pukar.rules.types import RuleResult
from pukar.rules.warranty import check_warranty
from pukar.schema.case import Case, PukarModel
from pukar.schema.common import Status

# Statuses that need no human attention. Every other status does.
CLEAR_STATUSES: Final = frozenset({Status.OK, Status.WITHIN})


class RulesConfig(PukarModel):
    """The legal configs the rules need, loaded together."""

    model_config = ConfigDict(frozen=True)

    limitation: LimitationConfig
    jurisdiction: JurisdictionConfig
    consumer_status: ConsumerStatusConfig
    territorial: TerritorialConfig
    fees: FeesConfig


class RulesReport(PukarModel):
    """All rule results for one case."""

    model_config = ConfigDict(frozen=True)

    results: tuple[RuleResult, ...]
    needs_human_review: bool
    review_reasons: tuple[str, ...]

    def result_for(self, rule: str) -> RuleResult:
        """Return the result of the named rule; raise ``KeyError`` if absent."""
        for result in self.results:
            if result.rule == rule:
                return result
        raise KeyError(rule)

    @property
    def follow_up_questions(self) -> tuple[str, ...]:
        """Questions still to ask the user, in rule order, without repeats."""
        questions = (
            str(result.evidence[FOLLOW_UP_QUESTION_KEY])
            for result in self.results
            if FOLLOW_UP_QUESTION_KEY in result.evidence
        )
        return tuple(dict.fromkeys(questions))


def load_rules_config(config_dir: Path | None = None, *, as_of: date | None = None) -> RulesConfig:
    """Load every legal config. Pass ``as_of`` to also reject stale files."""
    return RulesConfig(
        limitation=load_limitation(config_dir, as_of=as_of),
        jurisdiction=load_jurisdiction(config_dir, as_of=as_of),
        consumer_status=load_consumer_status(config_dir, as_of=as_of),
        territorial=load_territorial(config_dir, as_of=as_of),
        fees=load_fees(config_dir, as_of=as_of),
    )


def run_rules(
    case: Case,
    config: RulesConfig,
    actions: Mapping[str, Sequence[str]] | None = None,
) -> RulesReport:
    """Run every rule on the case.

    Args:
        case: The structured case. It is not modified.
        config: Legal configs from ``load_rules_config``.
        actions: Action text keyed by ``"STATUS/REASON_CODE"``. A result whose
            key is absent keeps empty ``next_actions``.

    Returns:
        A ``RulesReport``. A human review is needed if any rule is not clear, or
        if the case was already marked for review; earlier reasons are kept.
    """
    # Order matters: it is the order in which follow-up questions are asked.
    results: tuple[RuleResult, ...] = (
        check_completeness(case),
        check_consistency(case),
        check_limitation(case, config.limitation),
        check_consumer_status(case, config.consumer_status),
        check_pecuniary_jurisdiction(case, config.jurisdiction),
        check_territorial_jurisdiction(case, config.territorial, config.jurisdiction),
        check_complaint_fee(case, config.fees),
        check_warranty(case),
        check_parallel_proceedings(case),
    )
    if actions is not None:
        results = tuple(result.with_next_actions(actions.get(result.key, ())) for result in results)

    rule_reasons = [
        f"{result.rule}: {result.key}" for result in results if result.status not in CLEAR_STATUSES
    ]
    reasons = tuple(dict.fromkeys([*case.meta.review_reasons, *rule_reasons]))
    return RulesReport(
        results=results,
        needs_human_review=case.meta.needs_human_review or bool(reasons),
        review_reasons=reasons,
    )