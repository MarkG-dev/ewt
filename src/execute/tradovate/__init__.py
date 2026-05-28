"""Tradovate broker integration.

PHASE 3 — STUB ONLY. Build this out after parser passes the eval gate.

Documentation:
    - REST API: https://api.tradovate.com/
    - WebSocket: wss://md.tradovateapi.com/v1/websocket
    - Auth: OAuth-like flow with username/password + device_id
    - Demo endpoint: https://demo.tradovateapi.com/v1
    - Live endpoint: https://live.tradovateapi.com/v1

Build order:
    1. auth.py — OAuth flow + token refresh + secure storage
    2. orders.py — place_bracket(), modify_stop(), modify_target(), cancel()
    3. positions.py — list_positions(), reconcile_with_db()
    4. websocket.py — subscribe to order updates and position changes
    5. router.py — translate TradeIntent to Tradovate order payload(s)

Key invariants the implementation must enforce:
    - All entries are OCO brackets (entry + stop + target as one order)
    - Limit orders only, never market
    - Idempotency token on every order placement
    - WebSocket reconnect on disconnect with bounded backoff
    - On startup, fetch live positions and reconcile against DB
    - Broker is source of truth; DB updates from broker events, not the
      other way around
"""
from __future__ import annotations

from dataclasses import dataclass

from src.parse.schema import TradeIntent


@dataclass
class BracketOrderRequest:
    """A complete bracket order to place at Tradovate.

    Tradovate's API places this as a single 'OSO' order: the entry,
    plus two OCO child orders for stop and target.
    """

    instrument: str
    side: str  # "Buy" or "Sell" in Tradovate terms
    contracts: int
    entry_price: float
    entry_type: str  # "Limit" or "Stop" in Tradovate terms
    stop_price: float
    target_price: float | None
    client_order_id: str  # idempotency token


class TradovateClient:
    """Stub. Implement in Phase 3."""

    def __init__(self, *args, **kwargs) -> None:
        raise NotImplementedError(
            "TradovateClient not implemented. "
            "See src/execute/tradovate/__init__.py for build order."
        )

    async def authenticate(self) -> None:
        raise NotImplementedError

    async def place_bracket(self, req: BracketOrderRequest) -> str:
        """Return broker order ID."""
        raise NotImplementedError

    async def modify_stop(self, order_id: str, new_stop: float) -> None:
        raise NotImplementedError

    async def cancel(self, order_id: str) -> None:
        raise NotImplementedError

    async def list_positions(self) -> list[dict]:
        raise NotImplementedError
