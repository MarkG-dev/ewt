"""Tests for tiered position scaling."""
from __future__ import annotations

from src.risk.scaling import (
    Tier,
    advance_tier_checklist,
    max_contracts,
)


def test_shadow_allows_zero() -> None:
    r = max_contracts(account_equity=1_000_000, unlocked_tier=Tier.SHADOW)
    assert r.allowed_contracts == 0
    assert r.binding_constraint == "tier"


def test_money_does_not_unlock_tier() -> None:
    # $150k but only LIVE_1 unlocked -> capped at LIVE_1's 4 MES, not ES size
    r = max_contracts(account_equity=150_000, unlocked_tier=Tier.LIVE_1)
    assert r.instrument == "MES"
    assert r.allowed_contracts == 4
    assert r.binding_constraint == "tier"


def test_equity_gate_binds_when_low() -> None:
    # LIVE_2 unlocked but only $15k -> below $20k minimum
    r = max_contracts(account_equity=15_000, unlocked_tier=Tier.LIVE_2)
    assert r.allowed_contracts == 0
    assert r.binding_constraint == "equity"


def test_equity_caps_below_tier_max() -> None:
    # LIVE_4 unlocked (cap 6) with $150k at $30k/contract -> 5 contracts
    r = max_contracts(account_equity=150_000, unlocked_tier=Tier.LIVE_4)
    assert r.allowed_contracts == 5
    assert r.binding_constraint == "equity"


def test_tier_caps_below_equity() -> None:
    # LIVE_4 unlocked with $300k -> equity would allow 10 but tier caps at 6
    r = max_contracts(account_equity=300_000, unlocked_tier=Tier.LIVE_4)
    assert r.allowed_contracts == 6
    assert r.binding_constraint == "tier"


def test_advance_blocked_by_time() -> None:
    eligible, unmet = advance_tier_checklist(
        current_tier=Tier.LIVE_1,
        days_in_current_tier=10,       # need 30
        measured_capture_rate=0.80,
        account_equity=30_000,
    )
    assert not eligible
    assert any("days" in u for u in unmet)


def test_advance_blocked_by_capture() -> None:
    eligible, unmet = advance_tier_checklist(
        current_tier=Tier.LIVE_1,
        days_in_current_tier=45,
        measured_capture_rate=0.50,    # need 0.70
        account_equity=30_000,
    )
    assert not eligible
    assert any("capture" in u for u in unmet)


def test_advance_eligible_when_all_gates_met() -> None:
    eligible, unmet = advance_tier_checklist(
        current_tier=Tier.LIVE_1,
        days_in_current_tier=45,
        measured_capture_rate=0.75,
        account_equity=30_000,
    )
    assert eligible
    assert unmet == []


def test_cannot_advance_past_top() -> None:
    eligible, unmet = advance_tier_checklist(
        current_tier=Tier.LIVE_4,
        days_in_current_tier=999,
        measured_capture_rate=0.99,
        account_equity=1_000_000,
    )
    assert not eligible
