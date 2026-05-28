# Monte Carlo Analysis — EWT Scalp Strategy

**What this is:** 20,000 simulated trading years, each built by resampling Ricky Wen's real 121 months of published ES results (2016–2026), scaled to scalp-only (68% of the combined book) and haircut to realistic fills. This tells you the *distribution* of outcomes, not a single guess.

**Read this first — three honesty caveats:**

1. **The source data is hypothetical.** EWT states their trade table "is not based on actual trades and fills" and excludes commissions and slippage. We apply a capture haircut to compensate, but the underlying edge is idealized.
2. **The past is not the future.** Resampling assumes tomorrow's months look like the last decade's. The "recent-regime" section below stress-tests the more pessimistic assumption that the softer 2024–26 rate continues.
3. **Strategy death isn't modeled.** No simulation captures the risk that the edge simply stops working — regime change, Ricky retiring, subscriber crowding killing the alpha. Treat a catastrophic −50% year as a real tail the math here doesn't show.

---

## Method

- **Resample:** each simulated year draws 12 monthly point figures from the real 121, using 3-month blocks to preserve the way losing months cluster (block bootstrap).
- **Scalp scaling:** ×0.678, since the bot trades intraday scalps only, not the swing book.
- **Capture haircut:** realized points = hypothetical × capture rate. Base case 70%. This folds in slippage, missed fills, and parser imperfection.
- **Commissions:** −$5 per round turn per contract, ~172 scalp setups/year.
- **Drawdown:** within-year peak-to-trough of the cumulative monthly path (understates real intramonth pain).

---

## Base case — $150k, capture 70%, full 10-year distribution

| Contracts | Median year | Bad year (P5) | Great year (P95) | Losing-year odds | Median drawdown | Tail drawdown (P95) | Odds of >20% drawdown |
|---|---|---|---|---|---|---|---|
| 3 ES | +$28,700 (+19%) | −$700 (−0%) | +$72,000 | 5% | $9,500 | $18,400 | ~0% |
| **4 ES** | **+$37,800 (+25%)** | **−$1,600 (−1%)** | **+$96,200** | **6%** | **$12,800** | **$24,600** | **1%** |
| 5 ES | +$47,300 (+32%) | −$1,500 (−1%) | +$120,400 | 6% | $16,000 | $31,100 | 6% |
| 6 ES | +$56,600 (+38%) | −$1,900 (−1%) | +$145,900 | 6% | $19,200 | $37,400 | 24% |
| 8 ES | +$75,300 (+50%) | −$3,300 (−2%) | +$192,600 | 6% | $25,500 | $50,100 | 37% |

The "25–50% return" band maps to **4–8 ES contracts on $150k.** But notice the right-most column: the *return* scales linearly while the *drawdown risk* scales viciously. Going from 4 to 8 contracts doubles the median return but takes your odds of a >20% ($30k+) drawdown from 1% to 37%.

---

## Stress case — if the recent (2024–26) regime continues

The last ~3 years have run at roughly half the rate of 2020–2023. If that softer regime is the new normal (resampling only the recent 29 months):

| Contracts | Median year | Bad year (P5) | Losing-year odds | Tail drawdown (P95) |
|---|---|---|---|---|
| 4 ES | +20% | −6% | 11% | $30,700 |
| 6 ES | +29% | −8% | 10% | $45,700 |
| 8 ES | +40% | −10% | 10% | $61,000 |

Under this assumption, losing-year odds roughly double (to ~10%), median returns drop by a third, and drawdowns deepen. This is the scenario to underwrite against, not the rosy 10-year average.

---

## Capture sensitivity — the variable you can't yet measure

Everything hinges on what fraction of the hypothetical edge you actually capture. You won't know your real number until the bot logs 30+ days of live fills. At 6 ES on $150k:

| Capture rate | Median year | Losing-year odds | Tail drawdown |
|---|---|---|---|
| 55% (pessimistic) | +30% | 8% | $36,100 |
| 70% (base) | +40% | 7% | $44,100 |
| 85% (optimistic) | +49% | 7% | $52,400 |

If subscriber crowding pushes your real capture toward 55%, you keep most of the downside and lose a chunk of the upside. This asymmetry is why the rollout measures real capture on MES before sizing up.

---

## The verdict for $150k

- **4 ES is the prudent sweet spot:** ~25% median return, near-zero chance of a meaningful drawdown, downside floor around breakeven in a bad year.
- **5 ES is the practical ceiling for "low-drama":** ~32% median, drawdown risk still contained at 6%.
- **6–8 ES is where it gets dangerous:** the returns look great (+38% to +50%) but you're accepting a 1-in-4 to 1-in-3 chance of a $30–50k drawdown, and that's *before* accounting for unmodeled strategy-death risk.

To hit "25–50%" responsibly, target the low end (4 ES) and let strong years carry you higher, rather than sizing to 8 ES and praying. The high-contract path has the same expected value framing but a fundamentally different ruin profile.

**The number that matters more than any above:** your real, measured capture rate after 30 days on MES. Re-run `eval/monte_carlo.py` with that number plugged in, and these tables become *your* forecast instead of an estimate built on a hypothetical track record.
