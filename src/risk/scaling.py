"""Tiered position scaling.

Derives the maximum allowed contract count from two independent gates that
BOTH must pass:

  1. Equity gate    — do you have enough capital for this size?
  2. Tier gate      — have you UNLOCKED this size by proving the strategy
                      over time with real, measured fills?

The critical safety property: you cannot size up by depositing money. The
unlocked tier only advances when its gate requirements are met (time in
tier + measured capture rate + manual confirmation). Dumping $150k into the
account while still on Tier 1 keeps you at the Tier 1 cap.

This directly prevents the most common (and most expensive) retail mistake:
scaling size based on confidence or available capital rather than on
demonstrated, measured edge.

The tier you have unlocked is stored in the `config` table under
`unlocked_tier` and is advanced only by an explicit operator action that
also records the evidence (days live, measured capture). See
`advance_tier_checklist()` for the requirements.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum


class Tier(IntEnum):
    """Rollout tiers. You start at SHADOW and advance one step at a time."""

    SHADOW = 0      # demo only, no real money
    LIVE_1 = 1      # MES, prove real capture rate
    LIVE_2 = 2      # 1-2 ES, small live size
    LIVE_3 = 3      # 2-3 ES, meaningful size
    LIVE_4 = 4      # 4-6 ES, full deployment


@dataclass(frozen=True)
class TierSpec:
    """Definition of one tier."""

    tier: Tier
    instrument: str            # MES or ES
    max_contracts: int         # hard cap for this tier
    min_equity: float          # minimum account equity to operate here
    capital_per_contract: float  # equity required per contract (risk-based)
    min_days_in_prior_tier: int  # time gate before advancing INTO this tier
    min_measured_capture: float  # measured capture gate before advancing
    note: str


# The rollout ladder. Each tier's gate is checked against the PRIOR tier's
# track record before you may advance into it.
TIER_SPECS: dict[Tier, TierSpec] = {
    Tier.SHADOW: TierSpec(
        tier=Tier.SHADOW,
        instrument="MES",
        max_contracts=0,           # no real execution
        min_equity=0,
        capital_per_contract=0,
        min_days_in_prior_tier=0,
        min_measured_capture=0.0,
        note="Demo only. Parser must pass eval gate and run clean 3-4 weeks.",
    ),
    Tier.LIVE_1: TierSpec(
        tier=Tier.LIVE_1,
        instrument="MES",
        max_contracts=4,
        min_equity=2000,
        capital_per_contract=500,   # MES is cheap; cap is really about proving capture
        min_days_in_prior_tier=21,  # 3+ weeks clean shadow
        min_measured_capture=0.0,   # no prior live capture to measure yet
        note="MES only. Goal: measure your REAL capture rate vs the hypothetical table.",
    ),
    Tier.LIVE_2: TierSpec(
        tier=Tier.LIVE_2,
        instrument="ES",
        max_contracts=2,
        min_equity=20000,
        capital_per_contract=12000,
        min_days_in_prior_tier=30,  # 30 days on MES
        min_measured_capture=0.70,  # real capture must be >=70% of hypothetical
        note="First real ES size. Confirm drawdowns behave as simulated.",
    ),
    Tier.LIVE_3: TierSpec(
        tier=Tier.LIVE_3,
        instrument="ES",
        max_contracts=3,
        min_equity=60000,
        capital_per_contract=25000,
        min_days_in_prior_tier=60,  # 60 days on ES tier 2
        min_measured_capture=0.70,
        note="Meaningful size. Should have survived at least one losing stretch.",
    ),
    Tier.LIVE_4: TierSpec(
        tier=Tier.LIVE_4,
        instrument="ES",
        max_contracts=6,
        min_equity=150000,
        capital_per_contract=30000,  # ~25%/yr target, contains drawdown risk
        min_days_in_prior_tier=90,   # a full quarter at tier 3
        min_measured_capture=0.70,
        note="Full deployment. Per Monte Carlo, 4-5 ES is the low-drama zone even here.",
    ),
}


@dataclass(frozen=True)
class SizingResult:
    allowed_contracts: int
    instrument: str
    binding_constraint: str   # which gate is limiting size
    detail: str


def max_contracts(
    account_equity: float,
    unlocked_tier: Tier,
) -> SizingResult:
    """Compute the maximum contracts allowed right now.

    Takes the MINIMUM of:
      - the unlocked tier's hard cap
      - what the account equity supports at the tier's risk-per-contract

    Args:
        account_equity: current account equity in USD.
        unlocked_tier: the highest tier the operator has unlocked via gates.

    Returns:
        SizingResult with the allowed contract count and the binding reason.
    """
    spec = TIER_SPECS[unlocked_tier]

    if unlocked_tier == Tier.SHADOW:
        return SizingResult(0, spec.instrument, "tier", "Shadow tier: no live execution.")

    if account_equity < spec.min_equity:
        return SizingResult(
            0,
            spec.instrument,
            "equity",
            f"Equity {account_equity:,.0f} below tier minimum {spec.min_equity:,.0f}.",
        )

    # Equity-based cap (risk sizing)
    equity_cap = int(account_equity // spec.capital_per_contract)

    # Tier hard cap
    tier_cap = spec.max_contracts

    if equity_cap <= tier_cap:
        return SizingResult(
            max(equity_cap, 0),
            spec.instrument,
            "equity",
            f"Equity supports {equity_cap} {spec.instrument} at "
            f"{spec.capital_per_contract:,.0f}/contract (tier cap is {tier_cap}).",
        )

    return SizingResult(
        tier_cap,
        spec.instrument,
        "tier",
        f"Capped at tier {int(unlocked_tier)} limit of {tier_cap} {spec.instrument}. "
        f"Equity would allow {equity_cap}, but you must unlock the next tier first "
        f"(see advance_tier_checklist).",
    )


def advance_tier_checklist(
    current_tier: Tier,
    days_in_current_tier: int,
    measured_capture_rate: float,
    account_equity: float,
) -> tuple[bool, list[str]]:
    """Check whether the operator is eligible to advance to the next tier.

    This is intentionally NOT automatic. It returns whether the gates are met
    and a list of any unmet requirements. Advancing the unlocked_tier config
    value remains a deliberate manual action, so the human stays in the loop
    on every size increase.

    Args:
        current_tier: the tier currently unlocked.
        days_in_current_tier: calendar days operating at the current tier.
        measured_capture_rate: YOUR real capture (realized pts / hypothetical
            pts) measured from live fills at the current tier.
        account_equity: current equity.

    Returns:
        (eligible, unmet_requirements)
    """
    if current_tier == Tier.LIVE_4:
        return False, ["Already at the top tier. Do not size beyond LIVE_4 caps."]

    next_tier = Tier(int(current_tier) + 1)
    spec = TIER_SPECS[next_tier]
    unmet: list[str] = []

    if days_in_current_tier < spec.min_days_in_prior_tier:
        unmet.append(
            f"Need {spec.min_days_in_prior_tier} days in tier {int(current_tier)}; "
            f"have {days_in_current_tier}."
        )

    if measured_capture_rate < spec.min_measured_capture:
        unmet.append(
            f"Measured capture {measured_capture_rate:.0%} below required "
            f"{spec.min_measured_capture:.0%}. Re-run monte_carlo.py with your "
            f"real capture before sizing up."
        )

    if account_equity < spec.min_equity:
        unmet.append(
            f"Equity {account_equity:,.0f} below tier {int(next_tier)} minimum "
            f"{spec.min_equity:,.0f}."
        )

    return (len(unmet) == 0), unmet
