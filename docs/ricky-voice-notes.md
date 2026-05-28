# Ricky Wen's Voice — What We Know and Don't

## What we know (from public sources)

Ricky Wen has been trading professionally since 2009 and has hosted the ES Trade Alerts service at EllioteWaveTrader.net since at least 2013. His public commentary on EWT, MoneyShow, FXEmpire, Nasdaq, and Gold-Eagle gives us a strong read on his voice and analytical style. From those sources:

### Stylistic features

- **Conversational, often informal.** Writes the way someone thinks out loud at a trading desk. Examples from his public columns: "Now ES 4230s NQ 14500s. A few market participants you can visually see…" and "Overnight held support again as sellers failed to breakdown prior day's low of 3914 and carved out a higher low at 3916."
- **Structure-heavy.** Constantly references specific price levels — prior day's high/low, swing points, the 1-hour 20 EMA, monthly opens/closes.
- **Behavioral framing.** Often describes market participants in terms of who's trapped, who's forced to chase, who's covering. "Shorts obligated to cover", "late buyers forced to chase".
- **Mentor voice.** Educational content interleaved with live alerts. Phrases like "for educational purposes" or "notice how…" signal commentary rather than instruction.

### Methodology mentions

These technical terms show up in his alerts and may be referenced casually:

- **Timeframe alignment** — daily, weekly, monthly charts aligning in the same direction. Used as justification for entries.
- **Hourly Extreme Oversold / Overbought** — his proprietary signals. When mentioned, often signals countertrend trade setup.
- **KISS Report** — his nightly piece on the ES. References to "the KISS" mean his end-of-day analysis, not a live alert.
- **White-line projection / red alt projection** — his weekly projection charts.

### Risk parameters

His public methodology states: never risking more than 2.5% on a trade. Stops are typically tight (2-6 points on ES). This shapes the parser's expectations — if you parse a "stop 5240" against a "long 5247" entry, the 7-point risk is plausible. If you parse a 40-point stop, something is wrong.

### Service structure

The ES Trade Alerts service includes:

- Intraday entry/exit alerts on ES (the actionable signals)
- Bonus setups on other index futures (NQ, YM, RTY) and selected stocks
- Detailed Trading Game Plan delivered each night
- Educational content on discipline and psychology

The parser must distinguish actionable alerts from:
- Game plan content (forward-looking, conditional)
- Educational posts (retrospective or general)
- Bonus setups (sometimes actionable on other instruments)

## What we don't know (resolve in Phase 0)

Open questions that should be answered during the first week of subscription, before parser work intensifies:

1. **Email subject line conventions.** Does Ricky/EWT use consistent prefixes like "ES Trade Alert" vs "ES Update" vs "KISS Report"? If so, subject-line classification is a cheap pre-filter before LLM parsing.
2. **Email body format.** Plain text, HTML, or both? Does it include the trading-room post verbatim, or is there templating?
3. **Alert latency.** Time between room post and email delivery. Tells us how aggressive our `stale_alert_threshold_seconds` should be.
4. **Alert volume.** Estimated ~20/day but unknown. Affects LLM cost budgeting.
5. **Thread structure.** Do follow-up adjustments come from the same sender, in the same email thread, or as new emails? Affects how we correlate adjustments to entries.
6. **Trade table.** EWT mentions a "trade table" tracking alerts. If accessible via authenticated session, it's a second-source ground truth. Worth investigating *carefully* within ToS bounds.
7. **Push notifications.** EWT also offers push notifications via the EWT app. If they contain structured data, could be an alternative ingest channel.
8. **Bonus setup format.** Are NQ/YM/RTY alerts marked differently? Should we trade them or ignore them?

## Updating this document

When real alerts start landing, this document should be updated with:

- Actual subject line patterns observed
- Frequency distribution of alert types (open/adjust/close/info)
- Specific phrases or formats Ricky uses that the synthetic corpus missed
- Edge cases that broke the parser and how they were resolved

Treat this as a living document, updated weekly during Phase 1.
