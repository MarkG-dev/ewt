"""Tests for the TradeIntent schema validators."""
from __future__ import annotations

import pytest

from src.parse.schema import (
    Action,
    AdjustKind,
    EntryType,
    Instrument,
    Side,
    SizeModifier,
    TradeIntent,
)


def test_open_action_requires_side() -> None:
    with pytest.raises(ValueError, match="OPEN action requires side"):
        TradeIntent(
            action=Action.OPEN,
            confidence=0.9,
            side=None,
            instrument=Instrument.ES,
            entry=5247.0,
            entry_type=EntryType.LIMIT,
            stop=5240.0,
            raw_excerpt="long",
            rationale="explicit long",
        )


def test_adjust_action_requires_adjust_kind() -> None:
    with pytest.raises(ValueError, match="ADJUST action requires adjust_kind"):
        TradeIntent(
            action=Action.ADJUST,
            confidence=0.9,
            raw_excerpt="trim",
            rationale="trim",
        )


def test_trim_requires_size() -> None:
    with pytest.raises(ValueError, match="TRIM/ADD requires size"):
        TradeIntent(
            action=Action.ADJUST,
            adjust_kind=AdjustKind.TRIM,
            confidence=0.9,
            raw_excerpt="trim",
            rationale="trim",
        )


def test_move_stop_requires_new_stop() -> None:
    with pytest.raises(ValueError, match="MOVE_STOP requires new_stop"):
        TradeIntent(
            action=Action.ADJUST,
            adjust_kind=AdjustKind.MOVE_STOP,
            confidence=0.9,
            raw_excerpt="move stop",
            rationale="move stop",
        )


def test_valid_open() -> None:
    intent = TradeIntent(
        action=Action.OPEN,
        confidence=0.95,
        side=Side.LONG,
        instrument=Instrument.ES,
        entry=5247.0,
        entry_type=EntryType.LIMIT,
        stop=5240.0,
        targets=[5258.0],
        raw_excerpt="Long ES 5247, stop 5240, first target 5258.",
        rationale="explicit long with entry, stop, target",
    )
    assert intent.action == Action.OPEN
    assert intent.side == Side.LONG
    assert intent.entry == 5247.0


def test_valid_trim() -> None:
    intent = TradeIntent(
        action=Action.ADJUST,
        adjust_kind=AdjustKind.TRIM,
        size_modifier=SizeModifier.THIRD,
        confidence=0.92,
        raw_excerpt="trim a third",
        rationale="explicit trim a third",
    )
    assert intent.adjust_kind == AdjustKind.TRIM
    assert intent.size_modifier == SizeModifier.THIRD


def test_info_with_minimal_fields() -> None:
    intent = TradeIntent(
        action=Action.INFO,
        confidence=0.95,
        raw_excerpt="market commentary",
        rationale="post-fact commentary",
    )
    assert intent.action == Action.INFO
    assert intent.entry is None
