"""Parser eval harness.

Runs the parser against every labeled alert in the corpus and reports
metrics that determine whether the parser is ready for production use.

Usage:
    uv run python -m eval.run_eval                  # synthetic corpus
    uv run python -m eval.run_eval --real           # real archived corpus
    uv run python -m eval.run_eval --verbose        # show every mismatch

Validation gate thresholds (defined in metrics.py):
    - action_accuracy        >= 0.98
    - price_hallucination    == 0.00 (zero tolerance)
    - price_accuracy         >= 0.95 (within 0.25 points)
    - confidence_calibration meets target
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

import click
import structlog
from anthropic import AsyncAnthropic
from dotenv import load_dotenv

from eval.metrics import EvalReport, score_all
from src.parse.parser import Parser, ParserError
from src.parse.schema import TradeIntent

logger = structlog.get_logger(__name__)

CORPUS_DIR = Path(__file__).parent / "corpus"
SYNTHETIC_CORPUS = CORPUS_DIR / "synthetic_alerts.jsonl"
REAL_CORPUS = CORPUS_DIR / "real_alerts.jsonl"
SYNTHETIC_LABELS = Path(__file__).parent / "labels.jsonl"
REAL_LABELS = Path(__file__).parent / "labels_real.jsonl"


def load_jsonl(path: Path) -> list[dict]:
    """Load a JSONL file into a list of dicts."""
    if not path.exists():
        raise FileNotFoundError(f"Missing file: {path}")
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def join_corpus_with_labels(corpus: list[dict], labels: list[dict]) -> list[dict]:
    """Match alerts to labels by id."""
    label_by_id = {item["id"]: item["expected"] for item in labels}
    joined = []
    for alert in corpus:
        if alert["id"] not in label_by_id:
            logger.warning("missing_label", id=alert["id"])
            continue
        joined.append(
            {
                "id": alert["id"],
                "subject": alert.get("email_subject"),
                "body": alert["email_body"],
                "expected": TradeIntent.model_validate(label_by_id[alert["id"]]),
                "category": alert.get("category"),
            }
        )
    return joined


async def run_parser_on_corpus(
    parser: Parser, items: list[dict]
) -> list[tuple[dict, TradeIntent | ParserError]]:
    """Run the parser against each item; return paired results."""
    results = []
    for i, item in enumerate(items, start=1):
        print(f"  [{i}/{len(items)}] {item['id']}...", end="", flush=True)
        try:
            actual = await parser.parse(item["body"], item.get("subject"))
            results.append((item, actual))
            print(" ok")
        except ParserError as e:
            results.append((item, e))
            print(f" PARSER ERROR: {e}")
        except Exception as e:
            results.append((item, ParserError(str(e))))
            print(f" UNEXPECTED ERROR: {e}")
    return results


def print_report(report: EvalReport, verbose: bool) -> None:
    """Pretty-print the eval report."""
    print()
    print("=" * 60)
    print("PARSER EVAL REPORT")
    print("=" * 60)
    print(f"Total alerts:              {report.total}")
    print(f"Parser errors:             {report.parser_errors}")
    print()
    print("ACCURACY METRICS")
    print("-" * 60)
    print(f"Action classification:     {report.action_accuracy:.1%}  "
          f"{'PASS' if report.action_accuracy >= 0.98 else 'FAIL'} (≥98%)")
    print(f"Price hallucination rate:  {report.price_hallucination_rate:.1%}  "
          f"{'PASS' if report.price_hallucination_rate == 0 else 'FAIL'} (=0%)")
    print(f"Price extraction accuracy: {report.price_accuracy:.1%}  "
          f"{'PASS' if report.price_accuracy >= 0.95 else 'FAIL'} (≥95%)")
    print(f"Side classification:       {report.side_accuracy:.1%}")
    print(f"Adjust-kind accuracy:      {report.adjust_kind_accuracy:.1%}")
    print()
    print("CONFIDENCE CALIBRATION")
    print("-" * 60)
    print(f"Mean confidence (correct):   {report.mean_confidence_correct:.2f}")
    print(f"Mean confidence (incorrect): {report.mean_confidence_incorrect:.2f}")
    gap = report.mean_confidence_correct - report.mean_confidence_incorrect
    print(f"Calibration gap:             {gap:+.2f}  "
          f"{'PASS' if gap >= 0.10 else 'FAIL'} (≥0.10)")
    print()
    print("VALIDATION GATE")
    print("-" * 60)
    print(f"  {'✅ PASS - parser is eligible for shadow mode' if report.passes_gate() else '❌ FAIL - parser needs more work before shadow mode'}")
    print()

    if verbose or not report.passes_gate():
        print("MISMATCHES")
        print("-" * 60)
        for m in report.mismatches:
            print(f"\n  [{m['id']}] {m['category']}")
            print(f"    Alert: {m['body'][:120]}...")
            print(f"    Expected action: {m['expected_action']}")
            print(f"    Got action:      {m['actual_action']}")
            if m.get("price_issue"):
                print(f"    Price issue: {m['price_issue']}")
            print(f"    Rationale: {m['actual_rationale']}")
        print()


@click.command()
@click.option("--real", is_flag=True, help="Use real corpus instead of synthetic")
@click.option("--verbose", is_flag=True, help="Print all mismatches in detail")
@click.option("--model", default=None, help="Override parser model")
def main(real: bool, verbose: bool, model: str | None) -> None:
    """Run parser eval and print report."""
    load_dotenv(override=True)

    if real:
        corpus_path, labels_path = REAL_CORPUS, REAL_LABELS
        print(f"Running eval on REAL corpus: {corpus_path}")
    else:
        corpus_path, labels_path = SYNTHETIC_CORPUS, SYNTHETIC_LABELS
        print(f"Running eval on SYNTHETIC corpus: {corpus_path}")

    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        raise SystemExit("ANTHROPIC_API_KEY not set in env")

    parser_model = model or os.getenv("PARSER_MODEL", "claude-sonnet-4-6")
    print(f"Model: {parser_model}\n")

    corpus = load_jsonl(corpus_path)
    labels = load_jsonl(labels_path)
    items = join_corpus_with_labels(corpus, labels)
    print(f"Loaded {len(items)} labeled alerts\n")

    client = AsyncAnthropic(api_key=api_key)
    parser = Parser(client=client, model=parser_model)

    print("Running parser...")
    results = asyncio.run(run_parser_on_corpus(parser, items))

    report = score_all(results)
    print_report(report, verbose=verbose)

    if not report.passes_gate():
        raise SystemExit(1)


if __name__ == "__main__":
    main()
