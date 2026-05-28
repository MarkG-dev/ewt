"""Monte Carlo simulator for the EWT scalp strategy.

Resamples Ricky Wen's real published monthly results to produce a
distribution of annual outcomes at a given account size and contract count.

Once you have your OWN measured capture rate from 30+ days of live MES
trading, plug it into --capture and re-run. That turns this from an
estimate built on a hypothetical track record into your real forecast.

Usage:
    uv run python -m eval.monte_carlo --capital 150000 --contracts 4
    uv run python -m eval.monte_carlo --capital 150000 --contracts 6 --capture 0.55
    uv run python -m eval.monte_carlo --capital 50000 --contracts 2 --regime recent
    uv run python -m eval.monte_carlo --capital 150000 --contracts 4 --method iid

Caveats this tool CANNOT model:
    - Strategy death (edge stops working, regime change, crowding)
    - Real intramonth drawdowns (deeper than the monthly path shows)
    - The hypothetical nature of EWT's source data
Treat a catastrophic losing year as a real tail beyond these numbers.
"""
from __future__ import annotations

import argparse
import random
import statistics

# Ricky Wen's real combined monthly ES points, 2016-2026 (121 months),
# most recent first. Source: EWT ES Trade Table.
MONTHLY = [
    20.75, -8.00, 207.88, -85.00, -41.00, -11.81, 41.63, 31.19, 83.50, -47.50,
    9.50, -28.13, -35.63, 293.63, 20.69, 52.00, -21.00,
    60.75, -62.00, 123.25, 18.38, -177.25, 37.13, 108.50, 61.38, 126.75, -30.13, 89.88, 0.00,
    70.88, -49.19, 202.44, 152.06, 18.56, 12.94, 98.75, -88.13, 60.44, 255.31, 85.38, 167.75,
    35.88, 17.25, -91.50, 170.38, 241.75, 147.44, 71.88, -54.75, 128.93, -31.75, 22.88, 28.25,
    124.75, 71.63, 134.38, -30.58, 56.63, 32.50, -65.75, -3.75, 116.75, -183.50, 142.13, 4.50,
    79.50, 59.75, 28.38, -63.63, -17.38, -65.00, 59.38, 100.75, 425.25, 227.25, -15.75, 122.75,
    8.25, -20.25, 23.25, -22.75, -13.38, 87.75, -45.75, 48.00, 91.88, 3.00, 6.75, -71.00,
    -27.50, 51.13, -104.00, 4.63, 130.88, 110.50, 39.50, 76.00, -10.50, 158.75, -89.25, 39.75,
    52.50, 41.75, 35.75, -17.75, 153.75, 25.00, -73.00, -18.50, -2.50, 52.50, 16.50, 32.75,
    -3.00, 5.00, 30.50, 42.25, 24.00, -14.25, -56.00, 60.75,
]

# Constants derived from the trade-table analysis and ES contract specs.
SCALP_FRACTION = 0.678        # bot trades scalps only (68% of combined book)
DOLLAR_PER_POINT_ES = 50.0    # ES multiplier
SETUPS_PER_YEAR = 172         # approximate scalp setups/year
COMMISSION_PER_RT = 5.0       # $ per round turn per contract (Tradovate ES)
RECENT_MONTHS = 29            # 2024-2026, the softer regime


def block_draw(series: list[float], n: int = 12, block: int = 3) -> list[float]:
    """Draw n months using contiguous blocks to preserve autocorrelation."""
    out: list[float] = []
    while len(out) < n:
        start = random.randint(0, len(series) - block)
        out.extend(series[start : start + block])
    return out[:n]


def iid_draw(series: list[float], n: int = 12) -> list[float]:
    """Draw n months independently (destroys streak structure)."""
    return [random.choice(series) for _ in range(n)]


def simulate(
    contracts: int,
    capital: float,
    capture: float = 0.70,
    method: str = "block",
    regime: str = "full",
    trials: int = 20000,
    seed: int = 7,
) -> dict:
    """Run the Monte Carlo and return summary statistics."""
    random.seed(seed)
    series = MONTHLY[:RECENT_MONTHS] if regime == "recent" else MONTHLY
    draw = block_draw if method == "block" else iid_draw
    commission = SETUPS_PER_YEAR * COMMISSION_PER_RT * contracts

    annual_dollars: list[float] = []
    max_drawdowns: list[float] = []

    for _ in range(trials):
        months = draw(series)
        cum = peak = mdd = 0.0
        for mo in months:
            realized = mo * SCALP_FRACTION * capture * DOLLAR_PER_POINT_ES * contracts
            cum += realized
            peak = max(peak, cum)
            mdd = max(mdd, peak - cum)
        annual_dollars.append(cum - commission)
        max_drawdowns.append(mdd + commission)

    annual_dollars.sort()
    max_drawdowns.sort()

    def pct(arr: list[float], q: float) -> float:
        return arr[int(q / 100 * len(arr))]

    return {
        "contracts": contracts,
        "capital": capital,
        "capture": capture,
        "method": method,
        "regime": regime,
        "median": statistics.median(annual_dollars),
        "median_pct": statistics.median(annual_dollars) / capital * 100,
        "p5": pct(annual_dollars, 5),
        "p5_pct": pct(annual_dollars, 5) / capital * 100,
        "p25": pct(annual_dollars, 25),
        "p75": pct(annual_dollars, 75),
        "p95": pct(annual_dollars, 95),
        "p95_pct": pct(annual_dollars, 95) / capital * 100,
        "losing_year_pct": sum(1 for x in annual_dollars if x < 0) / len(annual_dollars) * 100,
        "median_dd": statistics.median(max_drawdowns),
        "p95_dd": pct(max_drawdowns, 95),
        "dd_over_20pct": sum(1 for x in max_drawdowns if x > 0.20 * capital)
        / len(max_drawdowns)
        * 100,
    }


def print_report(r: dict) -> None:
    def d(x: float) -> str:
        return f"${x:,.0f}"

    print()
    print("=" * 56)
    print("MONTE CARLO — EWT SCALP STRATEGY")
    print("=" * 56)
    print(f"Capital:       {d(r['capital'])}")
    print(f"Contracts:     {r['contracts']} ES")
    print(f"Capture rate:  {r['capture']:.0%}")
    print(f"Method:        {r['method']} bootstrap, {r['regime']} regime")
    print("-" * 56)
    print(f"Median year:   {d(r['median'])}  ({r['median_pct']:+.0f}%)")
    print(f"Bad year (P5): {d(r['p5'])}  ({r['p5_pct']:+.0f}%)")
    print(f"Great yr (P95):{d(r['p95'])}  ({r['p95_pct']:+.0f}%)")
    print(f"Losing-year odds:        {r['losing_year_pct']:.0f}%")
    print(f"Median drawdown:         {d(r['median_dd'])}")
    print(f"Tail drawdown (P95):     {d(r['p95_dd'])}")
    print(f"Odds of >20% drawdown:   {r['dd_over_20pct']:.0f}%")
    print()
    print("Caveats: source data is hypothetical; strategy death not modeled;")
    print("real intramonth drawdowns run deeper than shown.")
    print()


def main() -> None:
    p = argparse.ArgumentParser(description="Monte Carlo for EWT scalp strategy")
    p.add_argument("--capital", type=float, default=150000)
    p.add_argument("--contracts", type=int, default=4)
    p.add_argument("--capture", type=float, default=0.70, help="0.0-1.0 realized fraction")
    p.add_argument("--method", choices=["block", "iid"], default="block")
    p.add_argument("--regime", choices=["full", "recent"], default="full")
    p.add_argument("--trials", type=int, default=20000)
    args = p.parse_args()

    r = simulate(
        contracts=args.contracts,
        capital=args.capital,
        capture=args.capture,
        method=args.method,
        regime=args.regime,
        trials=args.trials,
    )
    print_report(r)


if __name__ == "__main__":
    main()
