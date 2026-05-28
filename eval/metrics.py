"""Scoring and metrics for parser eval."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from src.parse.parser import ParserError
from src.parse.schema import Action, TradeIntent

# Validation gate thresholds. Defined here as the single source of truth.
ACTION_ACCURACY_THRESHOLD = 0.98
PRICE_HALLUCINATION_TOLERANCE = 0.0   # zero hallucinated prices, ever
PRICE_ACCURACY_THRESHOLD = 0.95
PRICE_TOLERANCE_POINTS = 0.25         # within this many points = correct
CONFIDENCE_CALIBRATION_GAP = 0.10     # mean(correct) - mean(incorrect) >= this


@dataclass
class EvalReport:
    """Aggregate eval result."""

    total: int = 0
    parser_errors: int = 0
    action_correct: int = 0
    side_correct: int = 0
    adjust_kind_correct: int = 0
    adjust_kind_total: int = 0   # only counted when expected is adjust
    price_extractions_total: int = 0
    price_extractions_correct: int = 0
    price_hallucinations: int = 0
    confidences_correct: list[float] = field(default_factory=list)
    confidences_incorrect: list[float] = field(default_factory=list)
    mismatches: list[dict[str, Any]] = field(default_factory=list)

    @property
    def action_accuracy(self) -> float:
        return self.action_correct / self.total if self.total else 0.0

    @property
    def side_accuracy(self) -> float:
        return self.side_correct / self.total if self.total else 0.0

    @property
    def adjust_kind_accuracy(self) -> float:
        return (
            self.adjust_kind_correct / self.adjust_kind_total
            if self.adjust_kind_total
            else 1.0
        )

    @property
    def price_accuracy(self) -> float:
        return (
            self.price_extractions_correct / self.price_extractions_total
            if self.price_extractions_total
            else 1.0
        )

    @property
    def price_hallucination_rate(self) -> float:
        return self.price_hallucinations / self.total if self.total else 0.0

    @property
    def mean_confidence_correct(self) -> float:
        return (
            sum(self.confidences_correct) / len(self.confidences_correct)
            if self.confidences_correct
            else 0.0
        )

    @property
    def mean_confidence_incorrect(self) -> float:
        return (
            sum(self.confidences_incorrect) / len(self.confidences_incorrect)
            if self.confidences_incorrect
            else 0.0
        )

    def passes_gate(self) -> bool:
        """All thresholds must be met to advance to shadow mode."""
        gap = self.mean_confidence_correct - self.mean_confidence_incorrect
        return (
            self.action_accuracy >= ACTION_ACCURACY_THRESHOLD
            and self.price_hallucination_rate <= PRICE_HALLUCINATION_TOLERANCE
            and self.price_accuracy >= PRICE_ACCURACY_THRESHOLD
            and gap >= CONFIDENCE_CALIBRATION_GAP
            and self.parser_errors == 0
        )


def score_one(
    item: dict,
    actual: TradeIntent | ParserError,
    report: EvalReport,
) -> None:
    """Score one (item, actual) pair into the report."""
    report.total += 1

    if isinstance(actual, ParserError):
        report.parser_errors += 1
        report.mismatches.append({
            "id": item["id"],
            "category": item.get("category"),
            "body": item["body"],
            "expected_action": item["expected"].action.value,
            "actual_action": "ERROR",
            "actual_rationale": str(actual),
        })
        return

    expected: TradeIntent = item["expected"]
    is_correct = True
    price_issue: str | None = None

    # 1. Action classification
    if actual.action == expected.action:
        report.action_correct += 1
    else:
        is_correct = False

    # 2. Side (when expected has one)
    if expected.side is None:
        if actual.side is None:
            report.side_correct += 1
    elif actual.side == expected.side:
        report.side_correct += 1
    else:
        is_correct = False

    # 3. Adjust kind (only when expected is adjust)
    if expected.action == Action.ADJUST:
        report.adjust_kind_total += 1
        if actual.adjust_kind == expected.adjust_kind:
            report.adjust_kind_correct += 1
        else:
            is_correct = False

    # 4. Price extraction and hallucination
    #    Hallucination = parser emitted a number when expected had null
    #    Accuracy = within tolerance when both have numbers
    for field_name in ("entry", "stop", "new_stop", "new_target"):
        exp_val = getattr(expected, field_name)
        act_val = getattr(actual, field_name)

        if exp_val is None and act_val is not None:
            report.price_hallucinations += 1
            is_correct = False
            price_issue = f"hallucinated {field_name}={act_val}"
        elif exp_val is not None:
            report.price_extractions_total += 1
            if act_val is not None and abs(act_val - exp_val) <= PRICE_TOLERANCE_POINTS:
                report.price_extractions_correct += 1
            else:
                is_correct = False
                price_issue = f"{field_name}: expected {exp_val}, got {act_val}"

    # Targets list
    if expected.targets and not actual.targets:
        is_correct = False
        price_issue = price_issue or f"missing targets {expected.targets}"
    elif actual.targets and not expected.targets:
        report.price_hallucinations += 1
        is_correct = False
        price_issue = price_issue or f"hallucinated targets {actual.targets}"
    elif expected.targets and actual.targets:
        for exp_t, act_t in zip(expected.targets, actual.targets, strict=False):
            report.price_extractions_total += 1
            if abs(act_t - exp_t) <= PRICE_TOLERANCE_POINTS:
                report.price_extractions_correct += 1
            else:
                is_correct = False

    # 5. Confidence calibration
    if is_correct:
        report.confidences_correct.append(actual.confidence)
    else:
        report.confidences_incorrect.append(actual.confidence)
        report.mismatches.append({
            "id": item["id"],
            "category": item.get("category"),
            "body": item["body"],
            "expected_action": expected.action.value,
            "actual_action": actual.action.value,
            "price_issue": price_issue,
            "actual_rationale": actual.rationale,
        })


def score_all(results: list[tuple[dict, TradeIntent | ParserError]]) -> EvalReport:
    """Score the entire run."""
    report = EvalReport()
    for item, actual in results:
        score_one(item, actual, report)
    return report
