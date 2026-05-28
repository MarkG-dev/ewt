"""Risk engine.

Pre-trade validation. Every order passes through here before it reaches
the broker. Each check returns a Decision; the first failing check wins.

The risk engine is intentionally paranoid. False rejections (skipping
a valid trade) are cheap. False acceptances (executing a bad trade)
can be expensive.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import UTC, datetime, time

from src.parse.schema import Action, Instrument, TradeIntent
from src.risk.scaling import Tier, max_contracts


@dataclass(frozen=True)
class RiskDecision:
    """Outcome of running an intent through the risk engine."""

    allowed: bool
    reason: str

    @classmethod
    def allow(cls) -> RiskDecision:
        return cls(allowed=True, reason="all checks passed")

    @classmethod
    def reject(cls, reason: str) -> RiskDecision:
        return cls(allowed=False, reason=reason)


@dataclass
class RiskContext:
    """Information the risk engine needs that isn't in the intent itself."""

    current_market_price: float       # latest known price for the instrument
    open_contracts: int               # contracts already open across all positions
    daily_realized_pnl: float         # USD, signed
    daily_unrealized_pnl: float       # USD, signed
    kill_switch_active: bool
    alert_age_seconds: float          # how stale this alert is
    now: datetime                     # for time-of-day checks
    account_equity: float = 0.0       # current account equity in USD
    unlocked_tier: Tier = Tier.SHADOW  # highest tier unlocked via gates


@dataclass
class RiskLimits:
    """Configurable risk parameters. Loaded from env in production."""

    max_open_contracts: int = 1
    daily_loss_limit_usd: float = 500.0
    entry_slippage_tolerance_points: float = 1.0
    stale_alert_threshold_seconds: float = 90.0
    no_trade_rth_open_seconds: int = 90
    no_trade_pre_close_minutes: int = 5
    confidence_threshold: float = 0.85

    @classmethod
    def from_env(cls) -> RiskLimits:
        return cls(
            max_open_contracts=int(os.environ.get("MAX_OPEN_CONTRACTS", 1)),
            daily_loss_limit_usd=float(os.environ.get("DAILY_LOSS_LIMIT_USD", 500)),
            entry_slippage_tolerance_points=float(
                os.environ.get("ENTRY_SLIPPAGE_TOLERANCE_POINTS", 1.0)
            ),
            stale_alert_threshold_seconds=float(
                os.environ.get("STALE_ALERT_THRESHOLD_SECONDS", 90)
            ),
            no_trade_rth_open_seconds=int(
                os.environ.get("NO_TRADE_RTH_OPEN_SECONDS", 90)
            ),
            no_trade_pre_close_minutes=int(
                os.environ.get("NO_TRADE_PRE_CLOSE_MINUTES", 5)
            ),
            confidence_threshold=float(
                os.environ.get("PARSER_CONFIDENCE_THRESHOLD", 0.85)
            ),
        )


class RiskEngine:
    """Runs all pre-trade checks in order."""

    def __init__(self, limits: RiskLimits) -> None:
        self.limits = limits

    def evaluate(self, intent: TradeIntent, ctx: RiskContext) -> RiskDecision:
        """Run all checks. First failure wins."""
        # Info actions are never executed
        if intent.action == Action.INFO:
            return RiskDecision.reject("intent is info, not actionable")

        # Hard kill switch
        if ctx.kill_switch_active:
            return RiskDecision.reject("kill switch is engaged")

        # Stale alert
        if ctx.alert_age_seconds > self.limits.stale_alert_threshold_seconds:
            return RiskDecision.reject(
                f"alert is {ctx.alert_age_seconds:.0f}s stale (limit "
                f"{self.limits.stale_alert_threshold_seconds:.0f}s)"
            )

        # Confidence floor
        if intent.confidence < self.limits.confidence_threshold:
            return RiskDecision.reject(
                f"parser confidence {intent.confidence:.2f} below threshold "
                f"{self.limits.confidence_threshold:.2f}"
            )

        # Daily loss limit
        total_pnl = ctx.daily_realized_pnl + ctx.daily_unrealized_pnl
        if total_pnl <= -self.limits.daily_loss_limit_usd:
            return RiskDecision.reject(
                f"daily loss limit hit: {total_pnl:.2f} USD"
            )

        # Open positions limit (only for new entries)
        if intent.action == Action.OPEN:
            # Two caps govern size:
            #   1. tier sizing (dynamic, gate-based, can't be unlocked by deposits)
            #   2. limits.max_open_contracts (absolute manual ceiling from env)
            # The effective cap is the smaller of the two.
            sizing = max_contracts(ctx.account_equity, ctx.unlocked_tier)
            if sizing.allowed_contracts < 1:
                return RiskDecision.reject(
                    f"tier sizing allows 0 contracts: {sizing.detail}"
                )

            effective_cap = min(sizing.allowed_contracts, self.limits.max_open_contracts)
            if ctx.open_contracts >= effective_cap:
                if effective_cap == self.limits.max_open_contracts < sizing.allowed_contracts:
                    return RiskDecision.reject(
                        f"already at max open contracts ({ctx.open_contracts}); "
                        f"manual ceiling is {self.limits.max_open_contracts}"
                    )
                return RiskDecision.reject(
                    f"at tier sizing limit ({sizing.allowed_contracts} "
                    f"{sizing.instrument}, binding={sizing.binding_constraint}): "
                    f"{sizing.detail}"
                )

            # Entry must have a price (we route limit only)
            if intent.entry is None:
                return RiskDecision.reject("OPEN action requires a stated entry price")

            # Slippage check: market must be within tolerance of stated entry
            slippage = abs(ctx.current_market_price - intent.entry)
            if slippage > self.limits.entry_slippage_tolerance_points:
                return RiskDecision.reject(
                    f"market price {ctx.current_market_price} is "
                    f"{slippage:.2f}pts from entry {intent.entry} "
                    f"(tolerance {self.limits.entry_slippage_tolerance_points})"
                )

            # Stop must be present
            if intent.stop is None:
                return RiskDecision.reject("OPEN action requires a stated stop")

            # Sanity: stop must be on correct side of entry
            if intent.side and intent.side.value == "long":
                if intent.stop >= intent.entry:
                    return RiskDecision.reject(
                        f"long stop {intent.stop} not below entry {intent.entry}"
                    )
            elif intent.side and intent.side.value == "short":
                if intent.stop <= intent.entry:
                    return RiskDecision.reject(
                        f"short stop {intent.stop} not above entry {intent.entry}"
                    )

        # Time-of-day checks
        if not self._allowed_time_of_day(ctx.now):
            return RiskDecision.reject("outside allowed trading window")

        # Instrument check
        if intent.instrument is None:
            return RiskDecision.reject("instrument is required and was not set")

        return RiskDecision.allow()

    def _allowed_time_of_day(self, now: datetime) -> bool:
        """Block first/last N seconds of RTH session.

        Naive implementation: assumes ET = UTC-5 (no DST handling).
        Replace with zoneinfo for production.
        """
        # Convert to a rough ET time
        # TODO: use zoneinfo("America/New_York") for proper DST
        et_now = now.astimezone(UTC).replace(tzinfo=None)
        et_time = (et_now.hour - 5) % 24, et_now.minute, et_now.second

        # RTH is 9:30am - 4:00pm ET
        rth_open = time(9, 30)
        rth_close = time(16, 0)
        et_time_obj = time(et_time[0], et_time[1], et_time[2])

        if et_time_obj < rth_open or et_time_obj > rth_close:
            # Outside RTH — for ES futures, allow ETH trading
            return True

        # First N seconds of RTH
        seconds_since_open = (
            (et_time[0] - 9) * 3600 + (et_time[1] - 30) * 60 + et_time[2]
        )
        if 0 <= seconds_since_open < self.limits.no_trade_rth_open_seconds:
            return False

        # Last N minutes of RTH
        seconds_until_close = (
            (16 - et_time[0]) * 3600 - et_time[1] * 60 - et_time[2]
        )
        if 0 <= seconds_until_close < self.limits.no_trade_pre_close_minutes * 60:
            return False

        return True
