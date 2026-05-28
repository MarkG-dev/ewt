"""Tests for the risk engine."""
from __future__ import annotations

from datetime import UTC, datetime

import pytest

from src.parse.schema import (
    Action,
    AdjustKind,
    EntryType,
    Instrument,
    Side,
    TradeIntent,
)
from src.risk.engine import RiskContext, RiskEngine, RiskLimits
from src.risk.scaling import Tier


def make_open_intent(
    entry: float = 5247.0,
    stop: float = 5240.0,
    side: Side = Side.LONG,
    confidence: float = 0.95,
) -> TradeIntent:
    return TradeIntent(
        action=Action.OPEN,
        confidence=confidence,
        side=side,
        instrument=Instrument.ES,
        entry=entry,
        entry_type=EntryType.LIMIT,
        stop=stop,
        targets=[5258.0],
        raw_excerpt="long",
        rationale="test",
    )


def make_ctx(**overrides) -> RiskContext:
    defaults = {
        "current_market_price": 5247.0,
        "open_contracts": 0,
        "daily_realized_pnl": 0.0,
        "daily_unrealized_pnl": 0.0,
        "kill_switch_active": False,
        "alert_age_seconds": 5.0,
        # Mid-session: 15:30 UTC = 10:30 ET (engine uses UTC-5), safely away
        # from both the open and the close blackout windows.
        "now": datetime(2026, 6, 1, 15, 30, 0, tzinfo=UTC),
        # Unlock a live tier with sufficient equity so sizing permits 1+
        "account_equity": 30000.0,
        "unlocked_tier": Tier.LIVE_2,
    }
    defaults.update(overrides)
    return RiskContext(**defaults)


@pytest.fixture
def engine() -> RiskEngine:
    return RiskEngine(limits=RiskLimits())


def test_info_action_rejected(engine: RiskEngine) -> None:
    intent = TradeIntent(
        action=Action.INFO,
        confidence=0.95,
        raw_excerpt="commentary",
        rationale="test",
    )
    decision = engine.evaluate(intent, make_ctx())
    assert not decision.allowed
    assert "info" in decision.reason.lower()


def test_kill_switch_blocks(engine: RiskEngine) -> None:
    intent = make_open_intent()
    decision = engine.evaluate(intent, make_ctx(kill_switch_active=True))
    assert not decision.allowed
    assert "kill switch" in decision.reason.lower()


def test_stale_alert_rejected(engine: RiskEngine) -> None:
    intent = make_open_intent()
    decision = engine.evaluate(intent, make_ctx(alert_age_seconds=120.0))
    assert not decision.allowed
    assert "stale" in decision.reason.lower()


def test_low_confidence_rejected(engine: RiskEngine) -> None:
    intent = make_open_intent(confidence=0.70)
    decision = engine.evaluate(intent, make_ctx())
    assert not decision.allowed
    assert "confidence" in decision.reason.lower()


def test_slippage_too_large_rejected(engine: RiskEngine) -> None:
    intent = make_open_intent(entry=5247.0)
    decision = engine.evaluate(intent, make_ctx(current_market_price=5250.0))
    assert not decision.allowed
    assert "slippage" in decision.reason.lower() or "from entry" in decision.reason.lower()


def test_long_stop_above_entry_rejected(engine: RiskEngine) -> None:
    intent = make_open_intent(entry=5247.0, stop=5250.0)  # invalid: stop above entry
    decision = engine.evaluate(intent, make_ctx())
    assert not decision.allowed
    assert "stop" in decision.reason.lower()


def test_max_contracts_blocks_new_entry(engine: RiskEngine) -> None:
    intent = make_open_intent()
    decision = engine.evaluate(intent, make_ctx(open_contracts=1))
    assert not decision.allowed
    assert "max open contracts" in decision.reason.lower()


def test_daily_loss_limit_blocks(engine: RiskEngine) -> None:
    intent = make_open_intent()
    decision = engine.evaluate(intent, make_ctx(daily_realized_pnl=-600.0))
    assert not decision.allowed
    assert "loss limit" in decision.reason.lower()


def test_valid_intent_allowed(engine: RiskEngine) -> None:
    intent = make_open_intent()
    decision = engine.evaluate(intent, make_ctx())
    assert decision.allowed


def test_shadow_tier_blocks_live_entry(engine: RiskEngine) -> None:
    intent = make_open_intent()
    decision = engine.evaluate(intent, make_ctx(unlocked_tier=Tier.SHADOW))
    assert not decision.allowed
    assert "tier sizing allows 0" in decision.reason.lower()


def test_depositing_money_does_not_unlock_size() -> None:
    # $150k in the account but still on LIVE_1 (MES) tier -> capped at 4 MES
    # by the tier, regardless of the large equity. Raise the manual ceiling
    # so the TIER is the binding constraint we're testing.
    engine = RiskEngine(limits=RiskLimits(max_open_contracts=20))
    intent = make_open_intent()
    decision = engine.evaluate(
        intent,
        make_ctx(account_equity=150000.0, unlocked_tier=Tier.LIVE_1, open_contracts=4),
    )
    assert not decision.allowed
    assert "tier sizing limit" in decision.reason.lower()


def test_manual_ceiling_still_binds(engine: RiskEngine) -> None:
    # Default manual ceiling is 1; even though tier LIVE_2 allows 2, the
    # manual ceiling holds at 1.
    intent = make_open_intent()
    decision = engine.evaluate(intent, make_ctx(open_contracts=1))
    assert not decision.allowed
    assert "max open contracts" in decision.reason.lower()


def test_equity_below_tier_minimum_blocks(engine: RiskEngine) -> None:
    intent = make_open_intent()
    # LIVE_2 requires $20k; only $5k present
    decision = engine.evaluate(
        intent,
        make_ctx(account_equity=5000.0, unlocked_tier=Tier.LIVE_2),
    )
    assert not decision.allowed
    assert "tier sizing allows 0" in decision.reason.lower()
