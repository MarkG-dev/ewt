# EWT ES Trade Alerts → Tradovate Auto-Execution System

**Build spec for Claude Code**

---

## 1. Goal

Build a personal-use system that:
1. Captures Ricky Wen's ES Trade Alerts from EllioteWaveTrader.net via email
2. Parses each alert into a structured trade intent using an LLM
3. Executes the trade automatically on Tradovate (no human in loop at runtime)
4. Manages position state across the conversational alert stream (entry, trims, stop moves, exits)
5. Surfaces every action via Telegram for observability (not approval)

End state: fully autonomous, personal account only.

---

## 2. Non-negotiable constraints

- **No live execution until parser validation gate is passed** (see Section 7)
- **All entries use limit orders with slippage tolerance**, not market orders. Bad fills are worse than missed trades.
- **Broker is source of truth for position state.** Reconcile on every startup and every fill event.
- **Idempotency on email hash.** Same alert seen twice = one trade, ever.
- **Kill switch** lives in DB. One flag flip pauses all execution; system continues to log.

---

## 3. Architecture

Five logical components, deployable as one service:

```
┌──────────────────┐
│ 1. EMAIL LISTENER│  Gmail IMAP IDLE on dedicated inbox
└────────┬─────────┘
         │  raw email
         ▼
┌──────────────────┐
│ 2. PARSER        │  Claude Sonnet 4.6 with structured output
└────────┬─────────┘  + few-shot examples of Ricky's voice
         │  structured trade intent JSON
         ▼
┌──────────────────┐
│ 3. RISK ENGINE   │  Validates price sanity, position limits,
└────────┬─────────┘  daily loss, time filters, confidence floor
         │  approved order
         ▼
┌──────────────────┐
│ 4. EXECUTOR      │  Tradovate REST + WebSocket
└────────┬─────────┘  Places OCO bracket orders
         │  fills, position updates
         ▼
┌──────────────────┐
│ 5. STATE / OBS   │  Postgres state, Telegram notifications,
└──────────────────┘  daily P&L reports
```

---

## 4. Tech stack

| Layer | Choice | Why |
|---|---|---|
| Language | Python 3.12 | Best ecosystem for LLM + broker SDKs |
| HTTP framework | FastAPI | If we add webhooks later |
| LLM | Claude Sonnet 4.6 via Anthropic SDK | Best structured output quality at reasonable cost. Use Haiku 4.5 for the "is this a signal?" classifier to save tokens. |
| Database | Postgres (Supabase free tier) | Free, easy, has REST + auth if we ever need it |
| Hosting | Fly.io or Render | Both have persistent processes for IMAP IDLE |
| Email | Gmail IMAP IDLE on dedicated address | Simplest path; alternative is SendGrid Inbound Parse with custom domain |
| Broker | Tradovate REST + WebSocket | OAuth flow, well-documented |
| Notifications | python-telegram-bot | Free, instant, runs on phone |
| Testing | pytest + recorded alerts | Parser regression tests against archived corpus |

Avoid:
- Celery / Redis queues (overkill for single-user)
- Docker Compose locally (use `uv` + native processes)
- Webhook bridges like PickMyTrade (we want full control over latency and logic)

---

## 5. Repo structure

```
ewt-autotrader/
├── pyproject.toml
├── README.md
├── .env.example
├── src/
│   ├── ingest/
│   │   ├── imap_listener.py     # Gmail IMAP IDLE, dedupe, hand off raw emails
│   │   └── email_normalizer.py  # Strip HTML, extract body, metadata
│   ├── parse/
│   │   ├── parser.py            # Claude call with structured output schema
│   │   ├── schema.py            # Pydantic models for trade intent
│   │   ├── prompts/
│   │   │   ├── system.md        # Main parser prompt
│   │   │   └── few_shot.json    # Real Ricky alerts + labeled outputs
│   │   └── classifier.py        # Haiku-based "is this a signal?" pre-filter
│   ├── risk/
│   │   ├── engine.py            # Pre-trade validation rules
│   │   └── limits.py            # Config: max contracts, daily loss, time windows
│   ├── execute/
│   │   ├── tradovate/
│   │   │   ├── auth.py          # OAuth flow + token refresh
│   │   │   ├── orders.py        # Place / modify / cancel
│   │   │   ├── positions.py     # Query + reconcile
│   │   │   └── websocket.py     # Fill events, position updates
│   │   └── router.py            # Translates intent → broker order(s)
│   ├── state/
│   │   ├── db.py                # Postgres connection pool
│   │   ├── models.py            # SQLAlchemy models
│   │   └── migrations/          # Alembic
│   ├── observe/
│   │   ├── telegram.py          # Notification bot
│   │   └── reports.py           # Daily summary, weekly P&L
│   ├── modes/
│   │   ├── shadow.py            # Run parser + router against Tradovate demo
│   │   └── live.py              # Live trading mode
│   └── main.py                  # Wire everything together
├── eval/
│   ├── corpus/                  # Archived alerts (gitignored after archival)
│   ├── labels.jsonl             # Hand-labeled ground truth
│   ├── run_eval.py              # Score parser against labels
│   └── metrics.py               # Accuracy, hallucination rate, etc.
└── tests/
    ├── unit/
    └── integration/
```

---

## 6. Data model

Postgres tables (simplified):

```sql
alerts:
  id, email_hash UNIQUE, received_at, raw_body,
  parsed_json, parser_confidence, action_taken

positions:
  id, instrument, side, entry_price, contracts, opened_at, closed_at,
  origin_alert_id, current_stop, current_target

orders:
  id, position_id, tradovate_order_id, type (entry|stop|target|exit),
  status, price, contracts, placed_at, filled_at

events:
  id, kind (alert|order_placed|fill|error|kill_switch),
  payload jsonb, created_at

config:
  key, value  # kill_switch, daily_loss_limit, max_contracts, etc.
```

---

## 7. Phased build plan

### Phase 0 — Setup (Week 1, ~2 days work)
- [ ] Subscribe to EWT ES Trade Alerts
- [ ] Create dedicated Gmail address; configure EWT to send alerts there
- [ ] Open Tradovate demo account, generate API credentials
- [ ] Provision Supabase Postgres, Fly.io app, Telegram bot
- [ ] Initialize repo, set up `uv`, env management

### Phase 1 — Ingest + Archive (Weeks 1-4, ~3 days work)
- [ ] Build IMAP IDLE listener; dedupe by email hash
- [ ] Store every alert raw in `alerts` table
- [ ] Telegram ping on every received alert (sanity check)
- [ ] **Run for ~4 weeks while doing nothing else.** Goal: collect 80-200 real alerts as corpus.
- [ ] In parallel, hand-label each alert's correct parsed output → `eval/labels.jsonl`

### Phase 2 — Parser + Eval Harness (Week 4-5, ~3 days work)
- [ ] Define `schema.py` Pydantic models for trade intent
- [ ] Write `prompts/system.md` describing schema and Ricky's typical voice
- [ ] Build `parser.py` with Anthropic SDK structured output
- [ ] Embed 10-15 best examples in `few_shot.json`
- [ ] Build `eval/run_eval.py`: runs parser against entire labeled corpus, reports:
  - Action classification accuracy (open/adjust/close/info)
  - Price extraction accuracy (entry, stop, targets)
  - Hallucination rate (parser invented a price not in the alert)
  - Confidence calibration (does low confidence correlate with errors?)
- [ ] Iterate on prompt + few-shot until metrics hit targets:
  - **≥98% action classification accuracy**
  - **0% hallucination rate on prices** over the last 50 alerts
  - **≥95% price extraction accuracy** within 0.25 points

### Phase 3 — Executor + Risk Engine (Week 5-6, ~4 days work)
- [ ] Implement Tradovate OAuth + token refresh
- [ ] Implement order placement (limit entry + OCO bracket)
- [ ] Implement position query + reconciliation
- [ ] Implement WebSocket subscription for fills and position updates
- [ ] Build risk engine with these checks:
  - Entry price within N points of current market (configurable, suggest 1 pt for ES)
  - Total open contracts ≤ max
  - Daily realized + unrealized loss ≤ daily_loss_limit
  - Time-of-day filter (no entries 0-90s after RTH open, no entries in last 5min before close, no FOMC blackout if configured)
  - Parser confidence ≥ threshold (suggest 0.85)
  - Idempotency on alert hash
- [ ] All execution writes to `events` table

### Phase 4 — Shadow Mode (Weeks 6-10, runtime)
- [ ] Wire ingest → parse → risk → executor pointed at Tradovate **demo** account
- [ ] System runs autonomously against demo for 3-4 weeks
- [ ] Daily report: every alert, parser output, action taken, fill price, position changes
- [ ] Compare to manual room performance over same period
- [ ] Validation gate (all must be true to flip to live):
  - **Parser accuracy holds at production thresholds across 50+ consecutive live alerts**
  - **Zero hallucinated prices**
  - **Zero idempotency violations**
  - **Zero state-reconciliation mismatches between DB and Tradovate**
  - **Shadow P&L within ±20% of expected (manual)** — accounts for slippage realism

### Phase 5 — Live Cutover (Week 10+)
- [ ] Generate Tradovate live API credentials
- [ ] Update config to live endpoint
- [ ] **Start with MES (Micro E-mini) at 1 contract** — $5/point instead of $50/point
- [ ] Run for 30 days, monitor closely
- [ ] If healthy: scale to MES @ 5 contracts, then graduate to ES if desired

### Phase 6 — Hardening (ongoing)
- [ ] Add health check endpoint + uptime monitor (Better Stack or similar)
- [ ] Add automatic kill switch on: 3 consecutive parser errors, daily loss limit hit, WebSocket disconnect > 30s
- [ ] Weekly eval re-run against newer alerts to catch parser drift
- [ ] Quarterly review of risk parameters

---

## 8. Critical design decisions

### 8.1 Order types
Always use **limit orders for entries** with a tight slippage tolerance, not market orders. If price has already moved past Ricky's stated entry by more than N points (configurable, suggest 1 for ES), skip the trade. A missed trade is recoverable; a market order filled 3 points into the stop is not.

Always use **OCO brackets** (entry + stop + target as one Tradovate bracket order). The broker manages the stop and target even if our service crashes. This is critical.

### 8.2 Position threading
Alerts come as conversational threads. "Trim a third" or "stop to BE" must route to the correct open position. Strategy:
- Each new entry alert opens a position with a `origin_alert_id`
- Subsequent adjustment alerts are matched by (a) most recent open position in same instrument/side, (b) parser explicitly references the prior alert
- The LLM is asked to set `references_position_id` when it's clear from context
- If ambiguous, default to "most recent open position in same instrument" — this is the right answer 95% of the time given Ricky usually has one trade at a time

### 8.3 What "out" means
"Out" or "exit" alerts close the most recently opened position in the corresponding instrument. If no open position matches: log and ignore (don't go short on a "close longs" message when there's nothing to close).

### 8.4 Stale alert detection
Each alert has a `received_at`. If `now() - received_at > 90 seconds` at the moment of execution attempt (e.g., due to service restart or queue lag), reject. Worse than no trade is a trade based on a price that's already gone.

### 8.5 Reconciliation
On every service startup, query Tradovate for actual open positions. Compare to DB. If they disagree:
- Broker is source of truth; update DB to match
- Telegram alert with the discrepancy
- Pause execution until manually cleared

Also reconcile every 60 seconds during runtime. Cheap insurance.

### 8.6 LLM cost optimization
Two-stage parsing:
- **Haiku 4.5**: "Is this email a tradeable signal at all, or commentary/educational/admin?" Cheap classifier, runs on every email.
- **Sonnet 4.6**: Only invoked when Haiku says "yes, signal." Full structured parse.

Estimated cost at typical alert volume (~20 alerts/day, ~5 are tradeable signals): under $1/day.

### 8.7 Few-shot example management
The 10-15 few-shot examples in the system prompt are the highest-leverage piece of the parser. Curate them carefully:
- Cover all action types (open, adjust, close, info)
- Cover edge cases (ambiguous entries, multi-target setups, trims, stop-to-BE)
- Cover the "this looks like a signal but isn't" cases (educational posts, market commentary)
- Refresh quarterly as Ricky's voice or formatting evolves

---

## 9. Open questions to resolve during Phase 0

Things we can't know until subscription is live:

1. **Email format consistency.** Does EWT send alerts as plain text, HTML, or both? Is there structured metadata in headers?
2. **Alert latency.** How long between Ricky posting in the room and the email landing in Gmail?
3. **Alert volume.** Estimating ~20/day but unknown until measured.
4. **Trade table availability.** EWT mentions a "trade table" tracking alerts. If accessible via authenticated scrape or any API, it's a second-source ground truth for reconciliation. Worth investigating in Phase 0 (within ToS bounds).
5. **Push notification format.** EWT also sends push notifications — if rich and structured, could be a backup ingestion channel.
6. **ToS review.** Read the EWT subscriber agreement to confirm personal automation is permitted.

---

## 10. Costs

**Build:** ~10-15 days of focused dev work, spread over 8-10 weeks (mostly because Phase 1 archival runs in parallel with downtime).

**Runtime (monthly):**
- Fly.io: ~$5-10
- Supabase: free tier sufficient
- Claude API: ~$15-30 (Haiku + Sonnet hybrid at expected volume)
- Tradovate: ~$59 (platform subscription, may be required even for API access — verify in Phase 0)
- Telegram: free
- **Total: ~$80-100/month** plus EWT subscription

---

## 11. What to build first

When this gets handed to Claude Code, start here in order:

1. `src/ingest/imap_listener.py` + `src/state/models.py` for the `alerts` table. Get raw email archival running before anything else. This unblocks corpus collection, which is the longest-lead-time dependency.
2. Telegram notification for each received alert. Confirms ingest works in real time.
3. Stub `parser.py` that just logs the raw email. Even before the real parser exists, we want the pipeline shape in place.
4. Once you have ~50 archived alerts, hand-label them and build the real parser + eval harness.
5. Everything else.

Do not build the executor before the parser hits validation thresholds. The temptation will be to wire end-to-end first; resist. A working executor connected to a bad parser is a money pump pointed in the wrong direction.
