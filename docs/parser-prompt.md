# Parser Prompt Design Notes

This document explains *why* the parser system prompt (`src/parse/prompts/system.md`) is structured the way it is. Read this before modifying the prompt.

## Design principles

The prompt is built around four principles, in order of importance:

### 1. Asymmetric error cost: bias toward `info`

The cost of executing a non-trade (`info` misclassified as `open`) is much higher than the cost of missing a trade (`open` misclassified as `info`). The first puts your capital into a position based on a hallucinated reading of commentary. The second is just a missed opportunity.

The prompt repeats this principle in multiple places — under "Role", under "When in doubt", and in the final checks. Redundancy is intentional. We want the LLM to internalize the asymmetry.

### 2. Zero tolerance for price hallucination

The single worst failure mode is the parser emitting a price that does not appear in the alert. Every other error is recoverable. A hallucinated entry price gets you long at a level that has no relationship to the trade — your stop is wrong, your size is wrong, you're effectively gambling.

The prompt enforces this with:
- An explicit "NEVER invent a price" rule under each price field
- Examples showing what hallucination looks like
- A pre-emit checklist that includes "Did I invent any prices?"

The eval harness measures `price_hallucination_rate` separately from `price_accuracy` and the validation gate requires zero hallucinations, not just low rate.

### 3. Voice grounding via few-shot examples

The synthetic corpus in `eval/corpus/synthetic_alerts.jsonl` is doing two jobs:

1. **Eval**: measure parser accuracy.
2. **Training**: when the parser is in production, a subset of these examples will be embedded in the system prompt as few-shot demonstrations.

Once real alerts are archived, the few-shot examples should be replaced with real ones. The synthetic corpus is a bootstrap.

### 4. Auditability via raw_excerpt and rationale

Every TradeIntent includes:
- `raw_excerpt` — the literal substring of the alert that contains the signal
- `rationale` — one sentence explaining the classification

These exist because parser bugs are hard to debug without them. When the bot does something unexpected, you can read the rationale and see *why* the parser thought what it thought. When eval shows a mismatch, the rationale tells you whether the parser had the wrong logic or the wrong evidence.

These fields also serve as a self-check for the LLM. Being forced to write a rationale that references specific words in the alert makes hallucination harder.

## Field-by-field decisions

### action

Four values: `open`, `adjust`, `close`, `info`. Why not more granularity?

We considered separate values for trim, stop_to_be, target_move, etc. We chose to keep all of these under `adjust` with a separate `adjust_kind` enum because:
- The downstream system needs to know "is this modifying an existing position" first, then "how" second
- A flat enum with 10+ values is harder to classify accurately than a two-level hierarchy
- The risk engine treats all adjust types similarly (validate against existing position, then dispatch)

### confidence

Continuous 0.0 to 1.0, with calibration guidance. Not just a binary "actionable?" flag because:
- The downstream system can threshold at different confidence levels for different actions (e.g., require 0.9 for OPEN, 0.7 for CLOSE)
- Calibration is itself measurable — if mean confidence on correct classifications equals mean on incorrect ones, the LLM doesn't actually know what it knows
- Future versions can use confidence to route low-confidence alerts to a more expensive model for re-evaluation

### entry, stop, targets — all nullable

The schema is permissive about missing prices because Ricky often gives partial information ("long here, stop below the level"). Null means "not stated in this alert". The risk engine rejects orders with null in execution-relevant fields, but the parser shouldn't invent.

`targets` is a list because Ricky often gives multiple targets ("5260 trim a third, 5275 trim another third, 5290 runner"). Order matters.

### adjust_kind

Sub-classification only set when `action=adjust`. The enum captures the practical operations that show up in real alerts:
- `trim` — reduce size
- `add` — increase size
- `move_stop` — change stop price
- `move_target` — change target price
- `stop_to_be` — special case of move_stop, separated because of how common and idiomatic it is ("stop to BE")

### references_position

A free-text English description, not a structured ID. Why?

The parser has no knowledge of what positions are currently open. It can only describe what the alert seems to reference. Examples:
- "the long ES from earlier this morning"
- "the short at 5263"
- "the most recent ES position"

The downstream position manager has the actual position state and uses this string as a hint when matching. For most cases (single open position, alert references it without ambiguity), simple string matching is enough. For edge cases (multiple open positions, ambiguous references), the manager can defer or escalate.

This is a deliberate choice to push complexity downstream rather than make the parser smarter than it can reliably be.

## Iteration discipline

When the parser misclassifies something, the temptation is to add a rule to the prompt to fix that case. Resist for a few reasons:

1. **Prompt length matters.** Longer prompts are slower, more expensive, and sometimes *less* accurate as the model attention gets diluted.
2. **Rules compound badly.** Each rule interacts with every other rule. A prompt with 50 rules will have emergent contradictions.
3. **Few-shot beats rules.** If you can add an example that demonstrates the right behavior instead of a rule that describes it, do.

The discipline is:
1. First, try to fix it with a new few-shot example.
2. If that doesn't work, see if an existing rule needs sharpening (not adding).
3. Only as a last resort, add a new rule.

After every prompt change, run the full eval suite. Catching a regression on a previously-correct case is non-negotiable.

## Cost optimization

The two-stage parsing approach (Haiku classifier → Sonnet parser) is in the build spec but worth re-explaining here:

- **Haiku 4.5** classifies "is this email a tradeable signal at all, or pure commentary/educational/admin?" — a binary decision. Cheap, fast, runs on every email.
- **Sonnet 4.6** runs the full TradeIntent extraction only when Haiku says "signal". This is where the careful prompt above is invested.

The classifier is a separate prompt (see `src/parse/classifier.py`, to be built) with much simpler logic. If Haiku gets the binary classification wrong, the eval will catch it.

Approximate cost at 20 alerts/day:
- Haiku: 20 × ~500 tokens × $0.000001 ≈ $0.01/day
- Sonnet on 25% of alerts (the ~5/day that are actually signals): 5 × ~3000 tokens × $0.000003 ≈ $0.05/day
- Total: under $2/month for parsing.

If accuracy permits, this could be collapsed to a single Sonnet pass on everything, at maybe $5-10/month. The two-stage is worth it primarily for latency and to keep the main parser focused on harder cases.
