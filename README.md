# EWT Autotrader

Personal-use automated execution system for Ricky Wen's ES Trade Alerts (EllioteWaveTrader.net) → Tradovate.

## What this repo is

A starter scaffold for Claude Code to build out. The core architectural decisions are made; the parser prompt, schema, synthetic corpus, and eval harness are ready. The IMAP listener, DB models, and Telegram notifier are stubbed with working scaffolds. The Tradovate executor is a placeholder.

## Read these first, in order

1. **`docs/build-spec.md`** — full build plan, phases, validation gates, design decisions. The source of truth for what this system is.
2. **`docs/ricky-voice-notes.md`** — what we know (and don't) about Ricky's alert format. Critical context for parser work.
3. **`docs/parser-prompt.md`** — annotated walkthrough of the parser prompt design.

## Where to start building

Per the build spec, the strict order is:

1. **Phase 1: Ingest + Archive (`src/ingest/`, `src/state/`, `src/observe/`)**
   Get IMAP listening, raw email storage, and Telegram notifications working. This unblocks real corpus collection, which is the longest-lead-time dependency. **Do this before anything else.**

2. **Phase 2: Parser + Eval (`src/parse/`, `eval/`)**
   The synthetic corpus in `eval/corpus/synthetic_alerts.jsonl` and labels in `eval/labels.jsonl` let you develop the parser without waiting for real alerts. Iterate until eval metrics hit the thresholds defined in `eval/run_eval.py`. When the real corpus exists, swap it in.

3. **Phase 3: Risk + Execute (`src/risk/`, `src/execute/`)**
   Only after parser passes validation. Tradovate integration first against demo, then live.

4. **Phase 4: Shadow mode (`src/modes/shadow.py`)**
   Wire it all together against Tradovate demo. Run for 3-4 weeks.

5. **Phase 5: Live (`src/modes/live.py`)**
   Flip to live endpoint. Start with MES (Micro), 1 contract.

## Setup

```bash
# Requires Python 3.12+ and uv (https://docs.astral.sh/uv/)
cd ewt-autotrader
uv sync
cp .env.example .env
# Fill in .env with your credentials
uv run python -m src.main
```

## Repo layout

```
src/
  ingest/       Email capture (IMAP IDLE)
  parse/        LLM-based alert parser
  risk/         Pre-trade validation
  execute/      Tradovate broker integration
  state/        Postgres models + connection
  observe/      Telegram notifier, daily reports
  modes/        Shadow (demo) and live runners
  main.py       Entry point
eval/
  corpus/       Synthetic alerts (and later: real archived alerts)
  labels.jsonl  Ground truth labels
  run_eval.py   Parser accuracy harness
tests/          Unit tests
docs/           Build spec, voice notes, prompt design
```

## Critical reminders for whoever builds this

- **No live execution until eval thresholds are passed.** See validation gate in `docs/build-spec.md` §7.
- **Limit orders only**, never market orders. Slippage tolerance is configurable.
- **OCO brackets** for every entry (stop + target attached at the broker).
- **Broker is source of truth** for position state. Reconcile on startup and every 60s.
- **Idempotency** on email hash. Same email = one trade, ever.
- **Kill switch** in DB. One flag flip pauses execution.

If any of these become inconvenient, you're doing it wrong. They exist because the alternative is losing money in predictable ways.
