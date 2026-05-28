"""Shadow mode (Phase 4).

PHASE 4 — STUB ONLY. Build after parser passes the eval gate.

Wires: ingest → parse → risk → executor (against Tradovate DEMO).
Runs for 3-4 weeks before live cutover. Generates daily reports
comparing bot performance to manual room performance.

Validation gate to advance to live mode:
    - Parser accuracy holds at production thresholds across 50+ alerts
    - Zero hallucinated prices
    - Zero idempotency violations
    - Zero state-reconciliation mismatches
    - Shadow P&L within ±20% of expected (manual)
"""
from __future__ import annotations


async def run_shadow() -> None:
    raise NotImplementedError(
        "Shadow mode not implemented yet. "
        "Build after parser passes eval gate."
    )
