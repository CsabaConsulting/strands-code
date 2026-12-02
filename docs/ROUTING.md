# Model Routing

Per-ask model and thinking-budget routing via a cheap decision model (MODEL-03).
Routing is off until a strategy is configured — without one the CLI behaves
exactly as before.

## Concepts

- **Strategy**: a candidate model set plus freeform scenario directives
  (for example "trivial asks go cheap, deep refactors go big"). Lives globally
  (`~/.config/strands-code/routing.yaml`) or per repo (`./.agent/routing.yaml`);
  the repo file wins whole-file on conflict.
- **Decision calls**: before each ask, at idle, multi-candidate routing sends
  both `pick_model` and an ordered-union `pick_effort` (`off < minimal < low <
  medium < high < xhigh < max`, plus `auto` if any survivor lists it, `<= 8`
  choices; omitted when every survivor has `<= 1` level) in a single **1-RTT**
  `DecisionModel` call. Calibrated probability engines (`native`,
  `openrouter`, `local`, `decisions_api`) project and renormalize the 1-RTT
  `pick_effort` distribution onto the picked candidate's `levels`; choice-only
  `llm` keeps an exact match or snaps to the nearest-rank canonical level in
  `levels`. A scoped 2nd-call `pick_effort` runs only when the picked
  candidate declares custom non-canonical levels, or when 1-RTT `pick_effort`
  is missing, zero-overlap/invalid, or `Uncertain`. Single-candidate strategies
  skip `pick_model` and ask `pick_effort` only if `> 1` level. Each call
  carries your directives, candidate criteria prose, the current ask text
  only (truncated), and—once a prior main turn exists—compact, privacy-safe
  escalation metadata (`prev_model`, `prev_effort`, `prev_turn_failed`,
  `consecutive_failures`, omitted on Turn 1 and passed read-only to `/btw`,
  resetting on successful main turn, `/clear`, or manual `/model` switch),
  never chat history, tool results, or file contents. Prices and windows
  never enter the call; the model judges, code computes.
- **Deterministic pre-filtering**: before building `pick_model`, code
  filters candidates against turn capability requirements (never semantic
  or keyword/length heuristics):
  - **Modality fit (zero-file-read)**: on main turns, `@file` tokens are
    inspected via `os.lstat()` + extension lookup (zero file bytes read,
    ask text untouched) so image attachments exclude image-less candidates
    (`supports_images()`) and binary document attachments exclude
    document-less candidates (`supports_documents()`, e.g., Meta Muse or
    Ollama vision models). Post-routing `prepare_turn_prompt()` stays the
    authoritative policy/decoding gate.
  - **Context fit (`80%` threshold)**: candidates whose known context
    window fails `estimated_tokens < 0.80 * window` are excluded
    (`estimated_tokens` sums `agent.messages`, ask text, and text `@file`
    byte estimates on main turns, or forked `history` + question on
    `/btw`). Candidates with unknown windows (`window_for()` is `None`)
    fail open.
  - **Survivor handling**: `>= 2` survivors run normal routing; `1`
    survivor routes directly to `_decide_single_candidate()` (skipping
    `pick_model` and running `pick_effort` only if `> 1` level); `0`
    survivors hold on the current model immediately (`engine: filter`)
    with zero decision calls and a specific reason.
  - **`/btw` side spawns**: filter by forked `history + question` tokens
    only (modality exclusion stays off because `/btw` never attaches
    `@file` and `fork_btw_history()` converts unsupported image/document
    blocks into placeholders separately).
- **Engines**: all routing transports converge onto
  `strands.decisions.DecisionModel` (`TypeSafeDecisionModel`,
  `DecisionsAPIDecisionModel`, `OpenRouterDecisionModel`,
  `OllamaDecisionModel`, and optional `LLMDecisionModel`). Default setup
  uses OpenRouter `/api/alpha/decisions`, a local Ollama daemon
  (`/v1/systemone`, needs Ollama ≥0.35 plus a decision-model pull), and
  the native TypeSafe engine (`POST https://api.typesafe.ai/v1/systemone`,
  keyed by env-only `TYPESAFE_API_KEY`, pinned to `jev-1.13.0`).
  All 5 engines — including `decisions_api` (`decisionapi.net`,
  keyed by `JEV_API_KEY`, defaulting to `~typesafe/jev-latest`) and `llm`
  (any configured `provider/model` via `engine.llm_model`) — are configurable
  directly via `/route setup` or `routing.yaml`.
  The chain follows your ordered engines list, then holds the
  current model — no heuristic ever picks a model, and a short ask
  can still mean deep work.
- **Gate**: a `confidence_threshold` knob holds the current model when
  the top pick's probability falls below it (retrying next ask); only
  the model confidence gates — a weak effort read still routes.
- **Override**: a manual `/model` switch always wins over routing (it warns
  and offers cancel first); routed switches never fire mid-turn.
- **Visibility**: every routed ask prints one `Routed →` line (choice,
  both confidences, `~$/ask` delta); `/cost` carries the compact Routing
  entry including reported decision spend. `quiet: true` suppresses the
  routine line only — hold and failure notes always print.
- **Tie-break & SAAR cache economics**: when the top two probabilities fall
  within `tie_margin` (or on warm sessions when `current_model` trails within
  `tie_margin`), code breaks near-ties by effective turn cost: cold or small
  sessions (`< 4,096` accumulated tokens or `> 300s` idle) compare catalog
  prices, while **warm prefix-cache** sessions (`<= 300s` since the last main
  turn AND `>= 4,096` accumulated `agent.messages` tokens) price staying on
  `current_model` at `cache_read_tokens` vs cold switching at
  `cache_write_tokens` via `cache_prices_for()` (`route_cost_delta()` also
  uses history-aware warm/cold deltas). An optional `switch_margin` (`0.0..1.0`,
  default `0.0`) adds warm-cache hysteresis requiring
  `top_prob - current_prob > switch_margin` before leaving `current_model`.

## Quick start

1. Run `/route setup` and follow the guided flow: scope, an ordered
   engines list across all 5 engines (`native`, `decisions_api`, `openrouter`,
   `local`, `llm`), candidate picks from the live OpenRouter chat catalog
   (automatically prefixed with `litellm/openrouter/` for harness resolution
   and populated with default `levels` derived from each candidate's supported
   reasoning efforts, or `["off"]` for non-reasoning/aggregator targets),
   model ids for the listed engines only (an explicit decision-model
   choice from the separate decisions catalog, your Ollama tag, the
   pinned Jev list, or `llm_model`), then your directives. Setup auto-detects
   available keys — proposing `native` when `TYPESAFE_API_KEY` is set and
   `decisions_api` when `JEV_API_KEY` is set, alongside `openrouter` and
   `local` — and an empty line accepts the proposal.
2. Run `/route validate` to check the written file (candidates require
   non-empty, unique `levels`, unique IDs, and resolvable provider prefixes).
3. Ask normally — each ask routes pre-turn, including live same-model and
   single-candidate effort updates (`agent.model` and `/btw` side spawns)
   and unconditional effort validation against the target model. `/route off`
   disables routing for the session; `/route on` re-enables it; `/route status`
   reports the toggle plus the winning strategy file.

## Native engine

The native engine talks to TypeSafe's System One API directly instead
of through OpenRouter. It joins the ordered engines list like any
other engine; a listed native link with no `TYPESAFE_API_KEY` is
skipped with a one-line note, printed once per session (set
`skip_notes: false` to suppress it — the note prints even under
`quiet`, like hold notes).

`/route validate` live-pings the native engine with a cheap decision
call whenever native is listed and the file is otherwise valid. A
served ping appends `native: engine ok` naming the serving snapshot;
a rejected key (401/403) or an unknown model string (400) fails the
report with a fix line; transport failures append a warning leaving
validity unchanged, and a missing key skips the ping the same way.

Native spend is computed code-side from the reported input tokens at
the published flat rate ($0.042 per 1M input, output free) and
renders inline on the `/cost` routing line, folding into the session
totals; the `Prices:` provenance line marks it `native computed input
rate` since the API never reports spend itself. A native call never
renders as silent $0.

Calibration shares the 0.62/0.04 knobs and the shared baseline unless
probes prove divergence — same Jev model, different transport, so
identical verdicts are expected. A native-vs-OpenRouter verdict
disagreement is investigated as a bug, never resolved by preferring
either side.

Native model ids are full-semver or alias only: `jev-1.13.0` is the
pin, `jev-latest` is the explicit opt-in alias (it drifts — every
verdict logs the serving snapshot so moves stay visible).
Minor-only (`jev-1.13`) and prefixed (`typesafe/jev-1.13`) forms are
invalid on native and 400; use the pin.

## `decisions_api` & `llm` engines

Both extra `DecisionModel` engines can be configured via `/route setup` or
manually in `routing.yaml` (`/route validate` makes zero network calls for
them):

- **`decisions_api` (`decisionapi.net`, `JEV_API_KEY`):** multi-provider
  System One aggregator backed by `DecisionsAPIDecisionModel`,
  defaulting to `~typesafe/jev-latest` (override via
  `engine.decisions_api_model`), participating in `0.62`/`0.04`
  probability gating, reporting `cost n/a` in `/cost`, and emitting a
  one-line skip note when listed without `JEV_API_KEY`. Use `JEV_API_KEY`
  for `decisionapi.net` and `TYPESAFE_API_KEY` for direct TypeSafe
  (`api.typesafe.ai`) — the keys do not collide. Note: free models such
  as `respan/span-01-lite:free` on `decisionapi.net` support boolean
  `noul` questions only and reject multi-choice routing; keep
  `decisions_api_model` on a choice-capable model such as
  `~typesafe/jev-latest`.

```yaml
engine:
  order: [decisions_api, openrouter]
  decisions_api_model: ~typesafe/jev-latest
  decision_model: typesafe/jev-1.13
```

- **`llm` (`LLMDecisionModel`):** closed-choice structured-output routing
  using any configured `provider/model` in `engine.llm_model` (`effort="off"`,
  `web_search=False`, `caching=False`). Runs with `uncertainty=True` and
  per-question `Uncertain` preservation: an uncertain `pick_model` (or
  all-uncertain response) holds current immediately (`<engine> uncertain`)
  without guessing or falling back; a confident `pick_model` paired with an
  uncertain 1-RTT `pick_effort` runs a scoped 2nd-call `pick_effort` and, if
  still `Uncertain`, applies a safe candidate default (`"medium"` if in
  `levels`, else middle/first valid level passing `validate_routed_effort()`)
  so the model switch still routes cleanly. Bypasses numeric `0.62`/`0.04`
  gating (`model n/a, effort n/a`) and folds estimated USD spend into the
  `/cost` **estimated** lane (omitting the `actual` tag).

```yaml
engine:
  order: [llm]
  llm_model: openai/gpt-4o-mini
```

## Example strategies

Starting points only — model ids and prices drift. Each example carries the
date it was written; run `/route setup` to enumerate the live catalog and
`/route validate` after any manual edit.

Cheap default — two candidates with criteria prose behind one decision model:

```yaml
# Example: cheap default — written 2026-10-12. Starting point only; run
# /route setup for live ids, then /route validate.
candidates:
  - id: bedrock/us.amazon.nova-micro-v1:0
    tier: small
    criteria: Cheapest small model for trivial asks and one-liners.
    levels: [low]
  - id: bedrock/anthropic.claude-haiku-4-5-20251001-v1:0
    tier: mid
    criteria: Mid-size model for everyday feature work and debugging.
    levels: [low, high]
directives: >-
  Trivial asks go cheap; deep refactors go big.
  Judge the ask, not its length: short asks can still need depth.
# Gate knobs (current defaults; omit either to inherit it).
tie_margin: 0.04
confidence_threshold: 0.62
engine:
  order: [openrouter]
  # Decisions-catalog id — pick from /route setup, never an alias.
  decision_model: typesafe/jev-1.13
```

Single-candidate local file — the model call is skipped, effort still asks:

```yaml
# Example: single-candidate local file — written 2026-10-12. Starting
# point only; run /route setup for live ids, then /route validate.
candidates:
  - id: bedrock/anthropic.claude-haiku-4-5-20251001-v1:0
    tier: mid
    criteria: Everyday model; the effort question still runs each ask.
    levels: [low, high]
directives: >-
  Single candidate: the model call is skipped but the effort choice
  still asks how much thinking each ask needs.
engine:
  order: [local]
  local_model: nimble
  decision_model: typesafe/jev-1.13
```

## Manual edits

Manual file edits are allowed and expected — the schema is plain YAML:

- Top level: `candidates` (list, at most 26), `directives` (string),
  `engine` (mapping), `quiet` (true/false), `tie_margin`,
  `confidence_threshold`, and optional `switch_margin` (`0..1` numbers;
  defaults `0.04`, `0.62`, and `0.0` — omit any to inherit its default).
  Unknown top-level keys are ignored with a warning.
- Each candidate needs `id` plus non-empty unique `levels` (and optional
  `tier`, `note`, `criteria`, `benchmarks`; `load_strategy()` also
  order-preservingly deduplicates any duplicate candidate IDs or `levels`).
  `criteria` is the prose the decision
  call judges (cost words like "cheapest" plus role notes); without it
  the note, tier, or bare id stands in. Unknown keys skip that entry
  only — `/route validate` reports the skip reason with a fix.
- `levels` should use the harness effort names (`low`, `medium`, `high`,
  `off`, …); `validate_routed_effort()` runs unconditionally on every routed
  pick (including same-model picks) against `declared_effort_levels()`
  (Meta Muse, OpenAI families, and `~/.config/strands-code/model-capabilities.yaml`
  `effort_levels` overrides) plus harness provider checks, holding the
  current model cleanly instead of coercing down when unsupported. A
  candidate with missing or empty `levels` or an unknown provider prefix
  fails `/route validate`.
- **Declarative capability overrides** (`~/.config/strands-code/model-capabilities.yaml`):
  in addition to `media`, `reasoning`, and `streaming_tools`, override
  entries support `images: bool`, `documents: bool` (`images`/`documents`
  win over `media` shorthand on matching rules), and `effort_levels:
  [...]` (validated against canonical effort names: `minimal`, `low`,
  `medium`, `high`, `xhigh`, `max`, `off`).
- `benchmarks` is a user-editable snapshot (`swe_verified`, `lmarena_coding`,
  `aa_index`) stamped with a `pulled:` date; live prices come from the
  catalog at decision time, never from the snapshot.
- `engine.order` lists engines in try order (`native`, `openrouter`,
  `local`, `decisions_api`, `llm`; an empty list `[]` disables routing).
  `native_model` carries the pinned Jev id when `native` is listed;
  `decision_model` must be an OpenRouter decisions-catalog id (never an
  alias); `local_model` names your Ollama tag when `local` is listed
  (`nimble` is the default tag); `local_base_url` optionally re-points a
  non-loopback daemon; `decisions_api_model` sets an optional
  `decisionapi.net` model id (defaults to `~typesafe/jev-latest`);
  `llm_model` names the `provider/model` used by `llm`; and `skip_notes`
  (`true`/`false`, default `true`) governs keyless-skip notes. (Legacy
  `engine.primary` was retired in Phase 19.2 and is rejected with a
  migration message by `/route validate`.)
- Repo wins whole-file over global; delete or fix the repo file to fall back.
- Re-run `/route validate` after every manual edit — it judges the real file.

## Keys

Strategy files never hold keys. The OpenRouter key is runtime-supplied via
`OPENROUTER_API_KEY` (read at call time, sent header-only, never logged);
the native TypeSafe (`api.typesafe.ai`) key is runtime-supplied via
`TYPESAFE_API_KEY` and the `decisionapi.net` aggregator key via
`JEV_API_KEY` under the same posture (these two keys map to separate
hosts and never collide); the local daemon uses `OLLAMA_HOST` with no
key on loopback; `llm` reuses your configured model provider key.
Guided setup never prompts for keys and drops any `api_key`-shaped key
it finds.

## Troubleshooting

- `/route validate` names the winning source file and one line per candidate
  (`ok` or the skip reason), the gate knobs, the engine checks (the decider
  is judged against the cached decisions catalog — run `/cost refresh`
  first), and the directives note — each failure class carries a
  manual-edit fix.
- A corrupt repo file falls back to the global file with a warning; validate
  reports the fallback so the broken file gets fixed, not silently skipped.
- Decision calls that fail hold the current model and retry next ask; the
  hold note names the engine and cause (`Routing held on … (openrouter
  503; retrying next ask)`). Below-threshold picks hold with both numbers
  named; an all-unreachable ask pauses routing for the turn instead.
