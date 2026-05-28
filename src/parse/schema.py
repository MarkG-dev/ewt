"""Trade intent schema.

This is the structured output the parser emits for every alert.
It is the contract between the LLM and the rest of the system.

CRITICAL: This schema is also what gets passed to Claude as the
structured output specification. Changing field names or types
requires updating the system prompt and re-running the eval.
"""
from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class Action(str, Enum):
    """The kind of operation this alert describes.

    open    — new position entry
    adjust  — modification to an existing position (trim, stop move, add)
    close   — full exit of an existing position
    info    — commentary, education, projection, not actionable
    """

    OPEN = "open"
    ADJUST = "adjust"
    CLOSE = "close"
    INFO = "info"


class Side(str, Enum):
    LONG = "long"
    SHORT = "short"


class Instrument(str, Enum):
    """Supported futures contracts.

    ES   — E-mini S&P 500 ($50/point)
    MES  — Micro E-mini S&P 500 ($5/point)
    NQ   — E-mini Nasdaq-100 ($20/point)
    MNQ  — Micro E-mini Nasdaq-100 ($2/point)
    """

    ES = "ES"
    MES = "MES"
    NQ = "NQ"
    MNQ = "MNQ"


class EntryType(str, Enum):
    """How the entry order should be placed.

    market      — fill at next available price (DO NOT USE; we route limit instead)
    limit       — fill only at price or better
    stop        — trigger entry when market reaches price (breakout entry)
    conditional — wait for some external condition (rarely usable in auto mode)
    """

    MARKET = "market"
    LIMIT = "limit"
    STOP = "stop"
    CONDITIONAL = "conditional"


class SizeModifier(str, Enum):
    """For adjust actions: how much of the position to act on."""

    FULL = "full"
    HALF = "half"
    THIRD = "third"
    QUARTER = "quarter"


class AdjustKind(str, Enum):
    """For adjust actions: what kind of modification."""

    TRIM = "trim"               # reduce position size
    ADD = "add"                 # increase position size
    MOVE_STOP = "move_stop"     # adjust the stop loss
    MOVE_TARGET = "move_target" # adjust the take-profit target
    STOP_TO_BREAKEVEN = "stop_to_be"


class TradeIntent(BaseModel):
    """Structured representation of one parsed alert.

    The parser produces exactly one TradeIntent per alert email,
    even when the alert is non-actionable (action=info).
    """

    # --- Classification ---
    action: Action = Field(
        ...,
        description=(
            "The operation this alert describes. "
            "Default to 'info' if there is any uncertainty about actionability."
        ),
    )

    confidence: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description=(
            "Calibrated confidence in the classification. "
            "0.95+ = unambiguous. 0.80-0.94 = clear with minor inference. "
            "0.60-0.79 = likely but ambiguous. <0.60 = treat as info."
        ),
    )

    # --- Trade details (null when not applicable) ---
    side: Side | None = Field(
        None,
        description="Long or short. Null for info/close actions if not derivable.",
    )

    instrument: Instrument | None = Field(
        None,
        description="Futures contract. Default to ES if Ricky is talking about the S&P futures.",
    )

    entry: float | None = Field(
        None,
        description=(
            "Entry price. NULL if no specific price is stated in the alert. "
            "NEVER invent a price that is not literally present in the text."
        ),
    )

    entry_type: EntryType | None = Field(
        None,
        description="How the entry should be placed. Default to 'limit' for stated entries.",
    )

    stop: float | None = Field(
        None,
        description="Stop loss price. NULL if not stated. Do not invent.",
    )

    targets: list[float] = Field(
        default_factory=list,
        description="Take-profit target prices in order. Empty list if not stated.",
    )

    # --- Adjustment details (only for action=adjust) ---
    adjust_kind: AdjustKind | None = Field(
        None,
        description="For adjust actions: what kind of modification this is.",
    )

    size_modifier: SizeModifier | None = Field(
        None,
        description="For trim/add: fractional size. e.g. 'trim a third' → THIRD.",
    )

    size_contracts: int | None = Field(
        None,
        description="Absolute contract count if specified ('add 2 more'). Else null.",
    )

    new_stop: float | None = Field(
        None,
        description="For move_stop adjustments: the new stop price.",
    )

    new_target: float | None = Field(
        None,
        description="For move_target adjustments: the new target price.",
    )

    # --- Auditability ---
    references_position: str | None = Field(
        None,
        description=(
            "Free-text description of which prior position this alert refers to, "
            "based on context clues in the alert. e.g. 'the long ES from earlier'. "
            "Null if no prior position is referenced."
        ),
    )

    raw_excerpt: str = Field(
        ...,
        description=(
            "The exact substring of the alert text containing the trade signal. "
            "For info actions, this can be a short summary phrase. "
            "Used for downstream auditing and debugging."
        ),
    )

    rationale: str = Field(
        ...,
        description=(
            "One-sentence explanation of why the parser made this classification. "
            "Should reference specific words or phrases from the alert."
        ),
    )

    # --- Validators ---
    @model_validator(mode="after")
    def validate_consistency(self) -> TradeIntent:
        """Enforce internal consistency rules."""
        if self.action == Action.OPEN:
            if self.side is None:
                raise ValueError("OPEN action requires side")
            if self.entry is None:
                # An "open" with no price is suspicious. Allow it but the
                # risk engine will reject. Could downgrade to info at parser level.
                pass

        if self.action == Action.ADJUST:
            if self.adjust_kind is None:
                raise ValueError("ADJUST action requires adjust_kind")
            if self.adjust_kind == AdjustKind.TRIM:
                if self.size_modifier is None and self.size_contracts is None:
                    raise ValueError("TRIM requires size_modifier or size_contracts")
            if self.adjust_kind == AdjustKind.MOVE_STOP and self.new_stop is None:
                raise ValueError("MOVE_STOP requires new_stop")
            if self.adjust_kind == AdjustKind.MOVE_TARGET and self.new_target is None:
                raise ValueError("MOVE_TARGET requires new_target")

        if self.action == Action.INFO:
            # Info classifications should not have execution-relevant fields populated.
            # Not a hard error, but warn via the rationale if they are.
            pass

        return self
