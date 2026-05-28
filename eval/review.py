"""Interactive review tool — turn live alerts into labels.

For each archived alert that hasn't been reviewed yet:
  1. Show the raw email body
  2. Run the parser
  3. Show the parser's output
  4. Ask the human: correct / incorrect / skip
  5. Append the result to eval/labels_real.jsonl

The growing labels_real.jsonl becomes the real corpus we run the eval against
once we have enough alerts. Designed for fast review — single-key responses,
no typing required for the common "yes, that's right" path.

Usage:
    uv run python -m eval.review                   # review all unlabeled
    uv run python -m eval.review --limit 5         # just the next 5
    uv run python -m eval.review --redo 42         # re-review alert id=42
    uv run python -m eval.review --only-errors     # show only marked-wrong
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

import click
from anthropic import AsyncAnthropic
from dotenv import load_dotenv
from sqlalchemy import select

from src.parse.parser import Parser, ParserError
from src.parse.schema import TradeIntent
from src.state.db import get_session
from src.state.models import Alert

LABELS_PATH = Path(__file__).parent / "labels_real.jsonl"
BODY_PREVIEW_CHARS = 2000


def load_existing_labels() -> dict[int, dict]:
    """Read labels_real.jsonl into {alert_id: full_label_record}."""
    if not LABELS_PATH.exists():
        return {}
    out: dict[int, dict] = {}
    for line in LABELS_PATH.read_text().splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        out[rec["alert_id"]] = rec
    return out


def append_label(record: dict) -> None:
    """Append one label record to labels_real.jsonl."""
    LABELS_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LABELS_PATH.open("a") as f:
        f.write(json.dumps(record) + "\n")


def rewrite_labels(records: dict[int, dict]) -> None:
    """Rewrite labels_real.jsonl from a {id: record} dict (used for --redo)."""
    lines = [json.dumps(records[k]) for k in sorted(records)]
    LABELS_PATH.write_text("\n".join(lines) + ("\n" if lines else ""))


def render_body(body: str) -> str:
    """Truncate + indent the body for display."""
    if len(body) > BODY_PREVIEW_CHARS:
        body = body[:BODY_PREVIEW_CHARS] + f"\n... [truncated, {len(body) - BODY_PREVIEW_CHARS} more chars]"
    return "\n".join("  | " + line for line in body.splitlines())


def render_intent(intent: TradeIntent) -> str:
    """Pretty-print a TradeIntent for human review."""
    lines = [
        f"  action          = {intent.action.value}     confidence = {intent.confidence:.2f}",
        f"  side            = {intent.side.value if intent.side else 'null'}",
        f"  instrument      = {intent.instrument.value if intent.instrument else 'null'}",
        f"  entry / stop    = {intent.entry} / {intent.stop}",
        f"  targets         = {intent.targets}",
        f"  new_stop / tgt  = {intent.new_stop} / {intent.new_target}",
        f"  adjust_kind     = {intent.adjust_kind.value if intent.adjust_kind else 'null'}",
        f"  size_modifier   = {intent.size_modifier.value if intent.size_modifier else 'null'}",
        f"  references_pos  = {intent.references_position}",
        f"  raw_excerpt     = {intent.raw_excerpt[:120]}",
        f"  rationale       = {intent.rationale}",
    ]
    return "\n".join(lines)


def prompt_decision() -> str:
    """Single-key prompt. Returns 'y', 'n', 's', or 'q'."""
    while True:
        ans = input("\n  Decision? [y]es correct / [n]o wrong / [s]kip / [q]uit: ").strip().lower()
        if ans in ("y", "n", "s", "q"):
            return ans
        if ans == "":
            return "y"  # enter = yes (common case)
        print("  Please enter y, n, s, or q.")


async def review_one(
    parser: Parser, alert: Alert, existing: dict[int, dict]
) -> dict | None:
    """Review one alert. Returns the label record to append, or None to skip."""
    print("\n" + "═" * 78)
    print(f"  Alert id={alert.id}   received={alert.received_at}")
    print(f"  From: {alert.from_address}")
    print(f"  Subject: {alert.subject}")
    print(f"  Body ({len(alert.raw_body)} chars):")
    print("─" * 78)
    print(render_body(alert.raw_body))
    print("─" * 78)

    try:
        intent = await parser.parse(alert.raw_body, alert.subject)
    except ParserError as e:
        print(f"\n  ⚠️  PARSER ERROR: {e}")
        decision = prompt_decision()
        if decision == "q":
            raise KeyboardInterrupt
        if decision == "s":
            return None
        return {
            "alert_id": alert.id,
            "subject": alert.subject,
            "body": alert.raw_body,
            "parser_error": str(e),
            "human_marked_correct": False,
            "expected": None,
        }

    print("\n  PARSER OUTPUT:")
    print(render_intent(intent))

    decision = prompt_decision()
    if decision == "q":
        raise KeyboardInterrupt
    if decision == "s":
        return None

    return {
        "alert_id": alert.id,
        "subject": alert.subject,
        "body": alert.raw_body,
        "expected": intent.model_dump(mode="json"),
        "human_marked_correct": decision == "y",
        # If the human said "no", they'll need to hand-edit `expected` later.
        # The parser's output is still stored as a starting point.
    }


async def run_review(limit: int | None, redo_id: int | None, only_errors: bool) -> None:
    """Main review loop."""
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise SystemExit("ANTHROPIC_API_KEY not set")

    client = AsyncAnthropic(api_key=api_key)
    parser = Parser(client=client, model=os.getenv("PARSER_MODEL", "claude-sonnet-4-6"))

    existing = load_existing_labels()

    async with get_session() as session:
        query = select(Alert).order_by(Alert.id)
        result = await session.execute(query)
        all_alerts = list(result.scalars())

    if redo_id is not None:
        all_alerts = [a for a in all_alerts if a.id == redo_id]
    elif only_errors:
        all_alerts = [a for a in all_alerts
                      if a.id in existing and not existing[a.id].get("human_marked_correct", True)]
    else:
        all_alerts = [a for a in all_alerts if a.id not in existing]

    if not all_alerts:
        print("Nothing to review. (All alerts already labeled — use --redo <id> or --only-errors.)")
        return

    print(f"Reviewing {len(all_alerts)} alerts (limit={limit})...")

    reviewed = 0
    correct = 0
    wrong = 0
    skipped = 0

    try:
        for alert in all_alerts:
            if limit is not None and reviewed >= limit:
                break
            record = await review_one(parser, alert, existing)
            if record is None:
                skipped += 1
                continue
            if redo_id is not None:
                existing[alert.id] = record
                rewrite_labels(existing)
            else:
                append_label(record)
                existing[alert.id] = record
            reviewed += 1
            if record.get("human_marked_correct"):
                correct += 1
            else:
                wrong += 1
    except KeyboardInterrupt:
        print("\n  (quit)")

    print()
    print("═" * 78)
    print(f"  Reviewed: {reviewed}   correct: {correct}   wrong: {wrong}   skipped: {skipped}")
    print(f"  Total labeled now: {len(existing)}")
    print(f"  Labels file: {LABELS_PATH}")


@click.command()
@click.option("--limit", type=int, default=None, help="Stop after N reviews.")
@click.option("--redo", "redo_id", type=int, default=None, help="Re-review a specific alert id.")
@click.option("--only-errors", is_flag=True, help="Only show alerts previously marked wrong.")
def main(limit: int | None, redo_id: int | None, only_errors: bool) -> None:
    load_dotenv(override=True)
    asyncio.run(run_review(limit, redo_id, only_errors))


if __name__ == "__main__":
    main()
