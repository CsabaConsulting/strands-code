---
status: complete
phase: 29-smart-routing-economics-escalation-1-rtt-decisions
source:
  - 29-01-SUMMARY.md
  - 29-02-SUMMARY.md
  - 29-03-SUMMARY.md
started: 2026-12-02T06:26:00Z
updated: 2026-12-02T07:05:00Z
head: b580381
---

## Current Test

[testing complete]

## Tests

### 1. SAAR Warm Prefix-Cache Economics, `switch_margin` Hysteresis & History-Aware `route_cost_delta()`
expected: |
  - `is_warm_prefix_cache()` enforces exact `<= 300.0s` TTL and `>= 4,096` tokens, rejecting `None`/`bool`/negative/`NaN`/`Inf`.
  - `switch_margin` defaults to `0.0` in `routing.yaml`, validates `0.0..1.0`, and holds warm `current_model` when `top_prob - current_prob <= switch_margin` (without bypassing `confidence_threshold`).
  - `gate_model()` breaks near-ties in favor of warm `current_model` when warm cache read beats cold cache write, and `route_cost_delta()` reflects history-aware warm deltas.
result: pass
evidence: |
  Live functional & adversarial pre-check re-run on HEAD (b580381 after fix commit):
  - Fixed & Cleared (`b580381`): Added `_MARGIN_EPS = 1e-9` to `_warm_switch_margin_hold()`, `_saar_challengers()`, and `_saar_tie_winner()` (`routing/core.py:258-355`). Exact decimal boundaries (`0.52`/`0.48` at `tie_margin=0.04` and `0.62`/`0.32` at `switch_margin=0.30`) trigger warm-cache tie-break / `switch_margin` hold reliably without float-drift misses.
  - Cleared: `is_warm_prefix_cache()` enforces exact `<= 300.0s` TTL and `>= 4,096` tokens while rejecting `None`/`bool`/negative/`NaN`/`Inf`; `switch_margin` defaults to `0.0` and rejects `bool`/`> 1.0`/`NaN`; warm 60k near-tie favors warm `anthropic/claude-opus-4-6` while cold keeps `sonnet`; `switch_margin` respects `confidence_threshold`; `route_cost_delta()` reflects warm switch (`+$0.1950`) vs stay warm (`+$0.0000`) vs unpriced (`n/a`); `pytest` (`599 passed, 6 deselected`), `ruff`, `xenon`, `lint-imports` (`5/5`), and `D-24` all passed.
  - Gaps found: None.

### 2. Privacy-Safe Multi-Turn Escalation Metadata (`prev_*`), `/clear`/`/model` Resets & `/btw` Read-Only Snapshot
expected: |
  `build_decision_state()` omits `prev_*` keys on Turn 1, emits `{prev_model, prev_effort, prev_turn_failed, consecutive_failures}` thereafter with zero history/tool/file content, increments `consecutive_failures` only on failed main turns, resets on success/`/clear`/manual `/model`, and passes a read-only snapshot to `/btw`.
result: pass
evidence: |
  Live functional & adversarial pre-check on HEAD (b580381):
  - Cleared: `build_decision_state()` omits all `prev_*` keys on Turn 1 (`prev_model=None`) and bounds `prev_model[:200]`, `prev_effort[:50]` (`""` -> `None`), `bool(prev_turn_failed)`, and `max(0, consecutive_failures)` thereafter; `_record_turn_outcome()` increments `consecutive_failures` on `failed=True` without stamping `last_turn_monotonic` and resets failures + stamps `last_turn_monotonic` on success; `/clear` (`clear_prev_model=True`) returns to Turn 1 state; manual `/model` (`clear_prev_model=False`, only when `resolved_id is not None`) clears failures, `prev_effort`, and `last_turn_monotonic`; `_snapshot_turn_outcome()` isolates `/btw` so side mutations never affect `st["turn_outcome"]`; large sensitive strings in `agent.messages` never leak into main or `/btw` decision states.
  - Gaps found: None.

### 3. Per-Question `allow_unlisted_choices` & Per-Question `Uncertain` Preservation in Transports
expected: |
  `routing/transports.py` enforces per-question `allow_unlisted_choices` (`frozenset({"pick_effort"})`, failing closed on `str`/`bytes`/non-collections so `pick_model` stays strict) and preserves per-question `Uncertain` in `decision_result_to_engine_result()` when `pick_model` is valid and only `pick_effort` is `Uncertain`.
result: pass
evidence: |
  Live functional & adversarial pre-check on HEAD (b580381):
  - Cleared: `_SystemOneCustomDecisionModel._ask()` allowlists `(bool, set, frozenset, tuple, list)` and fails closed (`False`) on `str`, `bytes`, `dict`, `int`, `None`; `_parse_system_one_payload()` with `frozenset({"pick_effort"})` accepts unlisted effort choices (`"xhigh"`) while raising `StructuredOutputException` on unlisted `"pick_model"` (`"evil"`) and failing closed on `"pick_model"` string input; `decision_result_to_engine_result()` preserves `{"type": "uncertain", "reason": ...}` (with ANSI/control chars stripped and length `<= 200`) when `pick_model` succeeds and only `pick_effort` is `Uncertain`, collapses to `answers=None, uncertain=True` when `pick_model` or single-question Call-2 `pick_effort` is `Uncertain`, and returns `"invalid body"` when a requested question is omitted.
  - Gaps found: None.

### 4. Unified 1-RTT `{pick_model, pick_effort}` Routing, Projection/Snapping & Scoped Call-2 / `llm` Double-`Uncertain` Fallback
expected: |
  `routing/core.py:decide()` sends `{pick_model, pick_effort}` in 1 RTT across all 5 engines (omitting `pick_effort` when all survivors have `<= 1` level), projects calibrated probabilities or snaps `llm` choices onto `candidate.levels`, falls back to scoped Call 2 only for non-canonical levels or missing/invalid/uncertain 1-RTT effort, and applies safe candidate defaults if `llm` Call 2 is also `Uncertain`.
result: pass
evidence: |
  Live functional & adversarial pre-check on HEAD (b580381):
  - Cleared: `ordered_union_effort_levels()` returns `[]` when all survivors have `<= 1` level (omitting `pick_effort` from Call 1) and preserves canonical order `off < minimal < low < medium < high < xhigh < max` with `auto` appended; calibrated 1-RTT `decide()` projects/renormalizes `{"xhigh": 0.6, "high": 0.3, "low": 0.1}` onto `["low", "medium", "high"]` -> `("high", 0.75)` in `1` call (and returns `None` to trigger Call 2 on zero-mass overlap); `snap_effort_choice()` snaps `"xhigh"` -> `"high"`, breaks equidistant `"medium"` on `["low", "high"]` deterministically to `"low"`, and returns `None` for unlisted `"auto"`; on `llm` double-`Uncertain` for `openai/gpt-5-pro` (`levels=["low", "high"]`), Call 2 runs and `_safe_default_effort()` skips unsupported `"low"` to select valid `"high"` (combining Call 1 + Call 2 usage), while holding (`None`) when all candidate levels fail `validate_routed_effort()`.
  - Gaps found: None.

### 5. End-to-End Loop & `/btw` Integration, Docs Sync (`ROUTING.md` / `README.md`) & Archived Todo
expected: |
  Loop main turns & `/btw` thread warm/escalation state through 1-RTT decisions end to end, `docs/ROUTING.md` and `README.md` accurately document Phase 29 features, and `.planning/todos/done/2026-11-29-vsr-inspired-routing-and-effort-enhancements.md` is archived out of `pending/`.
result: pass
evidence: |
  Live functional & adversarial pre-check on HEAD (b580381):
  - Cleared: end-to-end `_route_pre_turn()` and `/btw` `_route_side_spawn()` on a warm `60k`-token session with prior failures (`prev_turn_failed=True, consecutive_failures=2`) each complete in `1` RTT (`{"pick_model", "pick_effort"}`), hold warm `anthropic/claude-opus-4-6` on exact `0.52`/`0.48` near-tie, project 1-RTT effort (`high`, `95%`), print history-aware `~$+0.0000/ask` transcript notes, and keep `/btw` strictly read-only on `turn_outcome`; `docs/ROUTING.md` (zero stale 2-RTT phrasing) and `README.md` are synced; `.planning/todos/pending/` is empty and `2026-11-29-vsr-inspired-routing-and-effort-enhancements.md` is archived in `.planning/todos/done/`.
  - Gaps found: None.

## Summary

total: 5
passed: 5
issues: 0
pending: 0
skipped: 0

## Gaps

None open (1 adversarial pre-check IEEE-754 boundary gap surfaced and fixed atomically during UAT at b580381 before sign-off).
