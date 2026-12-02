---
phase: 29-smart-routing-economics-escalation-1-rtt-decisions
requirements:
  - ROUTE-08
  - ROUTE-09
  - ROUTE-10
status: locked
locked: 2026-12-01
head: bf843ff
source_todo: .planning/todos/pending/2026-11-29-vsr-inspired-routing-and-effort-enhancements.md
---

# Phase 29: Smart Routing Economics, Escalation & 1-RTT Decisions — Context

**Gathered:** 2026-12-01
**Status:** Locked — ready for `/gsd-plan-phase 29`

<domain>
## Phase Boundary

Deliver the final three vSR-inspired routing enhancements cleanly on top of Phase 28's declarative capabilities and hard pre-filtering (`28-01..03`, verified & Nyquist-certified at `bf843ff`), sync `docs/ROUTING.md` and `README.md`, and archive the completed `v2.1` routing todo:

- **`ROUTE-08` (vSR #2 — SAAR Prefix-Cache-Aware Economics):** Incorporate `cache_prices_for()`, accumulated `agent.messages` tokens, and `last_turn_monotonic` prompt-cache TTL decay into `routing/core.py:gate_model()` and `routing/questions.py:route_cost_delta()`, plus optional `switch_margin` hysteresis on warm contexts, preserving restricted-module hygiene (`tests/cost/test_cost_context.py`).
- **`ROUTE-09` (vSR #3 — Multi-Turn Turn-Outcome Escalation Metadata):** Carry compact, privacy-safe turn-outcome metadata (`prev_model`, `prev_effort`, `prev_turn_failed`, `consecutive_failures`) in `routing/questions.py:build_decision_state()` from loop state `st`, never sending chat history, tool outputs, or file contents.
- **`ROUTE-10` (vSR #4 — Unified 1-RTT Model + Effort Decision):** Collapse multi-candidate model + effort routing into a single 1-RTT `pick_model` + canonical `pick_effort` request across all 5 `DecisionModel` engines (`native`, `openrouter`, `local`, `decisions_api`, `llm`), with level snapping, fallback to a 2nd `pick_effort` call only for non-standard candidate level sets or missing/uncertain effort, and per-question uncertainty preservation in `routing/transports.py:decision_result_to_engine_result()`.
</domain>

<decisions>
## Implementation Decisions

### **`D-01` (`ROUTE-08` — Warm Prefix-Cache TTL & Token Floor, 1A)**
- A session counts as having a **warm prefix cache** when BOTH hold:
  1. `last_turn_monotonic` is `<= 300` seconds (5 minutes) old relative to the routing decision timestamp.
  2. Accumulated context tokens (`estimate_messages_tokens(agent.messages)`) are `>= 4,096` tokens.
- Cold or small sessions (`< 4,096` history tokens or `> 300s` idle) keep standard single-ask pricing and raw catalog price tie-breaks.

### **`D-02` (`ROUTE-08` — Cache-Sticky Tie-Breaks, History-Aware `route_cost_delta()` & Optional `switch_margin`, 2A)**
- **Default-on when warm:** Cache-sticky near-tie resolution in `gate_model()` (favoring `current_model` on `<= tie_margin` near-ties when staying warm beats cold prefill + cache-write switch cost via `cache_prices_for()`) and history-aware `route_cost_delta()` are active automatically whenever the session satisfies `D-01`.
- **Optional `switch_margin` knob:** Add `switch_margin` to `_TOP_LEVEL_KEYS` in `strands_code_cli/routing/strategy.py`, parsed in `0.0..1.0` via `_parse_knob(..., "switch_margin", 0.0)` and defaulting to `0.0` (opt-in hysteresis).
- When `switch_margin > 0.0` on a warm session (`D-01`) and `current_model` is present in the surviving candidates/probabilities table, switching away from `current_model` requires `top_prob - current_prob > switch_margin`; otherwise hold/keep `current_model` with a clear warm-cache diagnostic note.
- Preserve restricted-module hygiene (`tests/cost/test_cost_context.py`: zero `os.environ` / `os.getenv` tokens and zero unnegated `"budget"`, `"enforce"`, `"quota"`, or `"halt"` substrings across `routing/` helpers where restricted, `cost/cost_context.py`, `dispatch/`, and `loop/`).

### **`D-03` (`ROUTE-09` — Privacy-Safe Turn-Outcome Escalation Metadata, 3A)**
- **Turn 1 omission:** Omit all `prev_*` keys from `build_decision_state()` on Turn 1 (when no prior main turn has executed in the session).
- **Both main turns and `/btw` once a prior turn exists:** Emit `prev_model`, `prev_effort`, `prev_turn_failed`, and `consecutive_failures` in `build_decision_state()` once a prior main turn exists, passing the main loop state's read-only snapshot into `/btw` (`_route_side_spawn`) as well. `/btw` turns NEVER mutate main loop `prev_*` or `consecutive_failures` counters.
- **Counter rules:**
  - `consecutive_failures` increments only on failed main agent turns (`failed=True` in `strands_code_cli/loop/core.py:1078`), while pre-turn attachment/routing holds that do not run a failed agent turn leave it unchanged.
  - Reset `consecutive_failures` to `0` (and clear `prev_turn_failed`) on any successful main turn, `/clear`, or manual `/model` switch.
  - Never transmit chat transcripts, tool results, or file contents in `build_decision_state()`.

### **`D-04` (`ROUTE-10` — Unified 1-RTT `pick_effort` Ordered Union & Snapping, 4A)**
- Send `{pick_model, pick_effort}` in a single 1-RTT `DecisionModel` request for multi-candidate routing across all 5 engines (`native`, `openrouter`, `local`, `decisions_api`, `llm`).
- **Ordered union criteria:** Build the 1-RTT `pick_effort` question from the ordered union of surviving candidates' declared `levels` using canonical rank order `("off", "minimal", "low", "medium", "high", "xhigh", "max")` plus `"auto"` if any survivor lists `"auto"` (`<= 8` choices). Omit `pick_effort` from Call 1 if every surviving candidate has `<= 1` effort level.
- **Per-question choice validation in `transports.py`:** Replace the request-wide `allow_unlisted = set(questions.keys()) == {"pick_effort"}` check (`strands_code_cli/routing/transports.py:893`) with per-question `allow_unlisted` (`q_id == "pick_effort"`) so `pick_model` always enforces strict candidate-id membership even when bundled with `pick_effort`.
- **Snapping onto picked candidate `C.levels`:**
  - Calibrated probability engines (`native`, `openrouter`, `local`, `decisions_api`): project/renormalize the 1-RTT `pick_effort` probability distribution onto `C.levels` and select the highest-probability valid level in `C.levels`.
  - Choice-only `llm` engine: keep `choice` if in `C.levels`, else snap to the nearest-rank canonical level in `C.levels`.
  - Fall back to a 2nd scoped `pick_effort` call **only** when `C` has custom/non-canonical levels outside the union or the 1-RTT `pick_effort` answer is missing, invalid, or `Uncertain`.

### **`D-05` (`ROUTE-10` — Per-Question `Uncertain` Handling on `llm`, 5A)**
- Update `strands_code_cli/routing/transports.py:decision_result_to_engine_result()` (`L791-875`) so `Uncertain` is tracked per question (e.g., `{"type": "uncertain", "reason": ...}`) instead of collapsing the entire `EngineResult` to `answers=None` when `pick_model` succeeded and only `pick_effort` returned `Uncertain` (if `pick_model` is `Uncertain` or every question is `Uncertain`, preserve the existing engine `uncertain=True` hold behavior).
- When `pick_model` yields a confident/valid model on `llm` and 1-RTT `pick_effort` is `Uncertain`:
  1. Run a scoped 2nd-call `pick_effort` against that picked candidate.
  2. If Call 2 is also `Uncertain`, fall back to a safe candidate default (`"medium"` if in `candidate.levels`, else middle/first valid level passing `validate_routed_effort()`) so the confident model pick still routes rather than holding.

### **Documentation & Milestone Closeout Scope**
- Sync `docs/ROUTING.md` and `README.md` with Phase 29 behavior (SAAR cache-sticky economics, optional `switch_margin`, `prev_*` escalation metadata, and 1-RTT routing).
- Move `.planning/todos/pending/2026-11-29-vsr-inspired-routing-and-effort-enhancements.md` to `.planning/todos/done/` once `ROUTE-08..10` pass verification.
</decisions>

<code_context>
## Existing Code Insights

### Reusable Assets & Integration Points
- `strands_code_cli/cost/cost_context.py:354-402` (`cache_prices_for()`, `cost_for(..., cache_read_tokens=..., cache_write_tokens=...)`) and `estimate_messages_tokens()`: already reused cleanly by `routing/questions.py` and `loop/routing_hook.py` within the 7-layer DAG (`routing -> cost`).
- `strands_code_cli/routing/core.py:213-240` (`gate_model()`): currently breaks `<= strategy.tie_margin` near-ties by uncached catalog `_price_total(model)`.
- `strands_code_cli/routing/questions.py:21-27,65-96` (`build_decision_state()`, `build_effort_question()`, `route_cost_delta()`, `format_routed_line()`): houses state payload, effort criteria map (`_EFFORT_CRITERIA`), and per-ask cost delta formatting.
- `strands_code_cli/routing/strategy.py:52-59,117-127,308-321` (`_TOP_LEVEL_KEYS`, `RoutingStrategy`, `_parse_knob()`): cleanly validates normalized `0.0..1.0` float knobs.
- `strands_code_cli/routing/transports.py:642-655,791-875,893,976,1129` (`_parse_system_one_payload`, `_first_uncertain_reason`, `decision_result_to_engine_result`, `_ask_custom_system_one_sync`, `_run_folded_system_one`, `run_llm_decision`): `build_folded_state_and_questions` and `_SystemOneCustomDecisionModel` already accept multi-question dicts; only `decision_result_to_engine_result()`'s whole-result `Uncertain` collapse and line `893`'s whole-request `allow_unlisted` need refinement.
- `strands_code_cli/loop/core.py:1065-1095,1279-1308` (`st` session dict, `_run_turn_attempts()`, `_finish_turn()`, `btw_session`) & `strands_code_cli/loop/routing_hook.py:123-156,337-390,660-729` (`_build_main_turn_signals`, `_build_side_turn_signals`, `_route_side_spawn`, `_route_pre_turn`).

### Constraints & Invariants (Inherited)
- **Out of scope / vSR guardrails:** Zero semantic response caching, zero Envoy/proxy sidecars, zero keyword/length heuristics (`docs/ROUTING.md`).
- **DAG & static gates:** `D-24` (`git diff ee42ea2 -- strands_code_agent/` empty), `lint-imports` (`5/5` contracts), `xenon --max-absolute B` (`CC <= 10` across `strands_code_cli`, `tests`, `scripts`), `ruff check` + `ruff format --check`, `uv lock --check`, and restricted-module hygiene (`tests/cost/test_cost_context.py`).
</code_context>

<deferred>
## Deferred Ideas

- Explicit user `/compact` hints during `/cost` display or post-turn cache hit telemetry alerts.
- `v2.2+` backlog (`SKILL-04`, `LOOP-05`, `TOOL-06`, `MODE-03`, `REVIEW-02`).
</deferred>

---

*Phase: 29-smart-routing-economics-escalation-1-rtt-decisions*
*Context gathered: 2026-12-01*
