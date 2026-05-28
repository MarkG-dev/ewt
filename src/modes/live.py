"""Live mode (Phase 5).

PHASE 5 — STUB ONLY. Activate only after shadow mode passes its
validation gate.

Same pipeline as shadow but pointed at Tradovate LIVE endpoint.
Starts with MES (Micro E-mini) at 1 contract for 30 days minimum
before any size increase.
"""
from __future__ import annotations


async def run_live() -> None:
    raise NotImplementedError(
        "Live mode not implemented yet. "
        "Activate only after shadow mode passes validation."
    )
