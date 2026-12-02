---
phase: 29-smart-routing-economics-escalation-1-rtt-decisions
plan: "03"
subsystem: routing
tags: [routing, 1-rtt, effort-snapping, llm-uncertain, docs, todo-archive]
requires:
  - 29-01
  - 29-02
provides:
  - "`CANONICAL_EFFORT_ORDER`, `CANONICAL_EFFORT_SET`, `ordered_union_effort_levels()`, `build_unified_effort_question()`, `project_effort_probabilities()`, and `snap_effort_choice()` in `strands_code_cli/routing/questions.py` (`D-04`, `ROUTE-10`)"
  - "1-RTT `{pick_model, pick_effort}` `decide()`, `_has_custom_levels()`, `_try_1rtt_llm_effort()`, `_try_1rtt_effort()`, `_safe_default_effort()`, and Call-2 fallback in `_resolve_effort()` in `strands_code_cli/routing/core.py` (`D-04`, `D-05`, `ROUTE-10`)"
  - "Updated 1-RTT & Call-2 fallback test coverage across `tests/routing/test_routing.py`, `tests/routing/test_routing_strategy.py`, and `tests/loop/test_loop_routing.py`"
  - "Synced `docs/ROUTING.md`, `README.md`, and archived vSR todo at `.planning/todos/done/2026-11-29-vsr-inspired-routing-and-effort-enhancements.md`"
affects:
  - strands_code_cli/routing/questions.py
  - strands_code_cli/routing/core.py
  - tests/routing/test_routing.py
  - tests/routing/test_routing_strategy.py
  - tests/loop/test_loop_routing.py
  - docs/ROUTING.md
  - README.md
  - .planning/todos/done/2026-11-29-vsr-inspired-routing-and-effort-enhancements.md
tech-stack:
  added: []
  patterns:
    - "1-RTT ordered-union routing: `ordered_union_effort_levels()` builds canonical `off < minimal < low < medium < high < xhigh < max` (+ `auto`, max 8 choices) and omits `pick_effort` when every surviving candidate has `<= 1` level"
    - "Engine-aware projection & snapping: calibrated probability engines (`native`, `openrouter`, `local`, `decisions_api`) renormalize `pick_effort` onto `candidate.levels` via `project_effort_probabilities()`; choice-only `llm` keeps exact matches or snaps to nearest canonical rank via `snap_effort_choice()`"
    - "Scoped Call-2 & `llm` double-`Uncertain` resilience: Call 2 runs only for custom non-canonical levels, missing/zero-overlap 1-RTT effort, or `Uncertain`; if `llm` returns `Uncertain` on Call 2 after a confident `pick_model`, `_safe_default_effort()` picks `'medium'` (if present) or middle/first level passing `validate_routed_effort()`"
key-files:
  created:
    - .planning/phases/29-smart-routing-economics-escalation-1-rtt-decisions/29-03-SUMMARY.md
    - .planning/todos/done/2026-11-29-vsr-inspired-routing-and-effort-enhancements.md
  modified:
    - strands_code_cli/routing/questions.py
    - strands_code_cli/routing/core.py
    - tests/routing/test_routing.py
    - tests/routing/test_routing_strategy.py
    - tests/loop/test_loop_routing.py
    - docs/ROUTING.md
    - README.md
decisions:
  - "Extracted `_try_1rtt_llm_effort()` from `_try_1rtt_effort()` so every function in `strands_code_cli/routing/core.py` stays at `CC <= 10` (`xenon --max-absolute B`)"
  - "Updated `test_nyquist_llm_effort_uncertain_stale_choice_and_effort_faults` in `tests/routing/test_routing_strategy.py` to use a reasoning-capable candidate (`bedrock/anthropic.claude-haiku-4-5-20251001-v1:0`) so `_safe_default_effort()` exercises real `validate_routed_effort()` checks alongside `pick_model=Uncertain` hold"
  - "Split `test_custom_level_falls_back_to_call_2`, `test_project_effort_probabilities_helper`, and `test_snap_effort_choice_helper` in `tests/routing/test_routing.py` to keep all test methods `CC <= 10`"
requirements-completed:
  - ROUTE-10
status: complete
completed: "2026-12-02T06:14:17Z"
---

# Phase 29 Plan 03: Unified 1-RTT Model + Effort Decision, Snapping, `llm` Uncertain Fallback & Closeout (`ROUTE-10`) Summary

Delivered 1-RTT `{pick_model, pick_effort}` ordered-union routing across all 5 `DecisionModel` engines (`native`, `openrouter`, `local`, `decisions_api`, `llm`) with calibrated probability projection, nearest-rank canonical snapping, scoped Call-2 fallback, `llm` double-`Uncertain` safe candidate defaults, synced routing docs, archived vSR todo, and all 8 full-repo CI gates green (`ROUTE-10`, `D-04`, `D-05`).

## Summary of Changes

- **Ordered-Union Builder, Projection & Snapping (`D-04`, `T-29-06`):**
  - Added `CANONICAL_EFFORT_ORDER`, `CANONICAL_EFFORT_SET`, `ordered_union_effort_levels()`, `build_unified_effort_question()`, `project_effort_probabilities()`, and `snap_effort_choice()` in [strands_code_cli/routing/questions.py](../../../strands_code_cli/routing/questions.py).
- **1-RTT Routing, Scoped Call-2 Fallback & `llm` Safe Default (`D-04`, `D-05`, `T-29-06`, `T-29-07`):**
  - Added `_has_custom_levels()`, `_safe_default_effort()`, `_try_1rtt_llm_effort()`, and `_try_1rtt_effort()` in [strands_code_cli/routing/core.py](../../../strands_code_cli/routing/core.py).
  - Updated `_resolve_effort()`, `_evaluate_model_answer()`, and `decide()` so multi-candidate routing sends `{pick_model, pick_effort}` in 1 RTT (omitting `pick_effort` when all surviving candidates have `<= 1` level), projects/snaps 1-RTT answers onto `candidate.levels`, falls back to scoped Call 2 `_decide_effort()` only for custom levels or missing/zero-overlap/`Uncertain` effort, and applies `_safe_default_effort()` when `llm` returns `Uncertain` on Call 2 after a confident `pick_model`.
- **Test Updates & `ROUTE-10` Coverage:**
  - Added `_unified_payload()`, `_native_unified_payload()`, `_wants_effort_only()`, and `TestPhase29Unified1RttRouting`, and updated legacy 2-RTT mocks in [tests/routing/test_routing.py](../../../tests/routing/test_routing.py).
  - Updated `TestPhase17NyquistStrategyAndCoreBranches.test_nyquist_llm_effort_uncertain_stale_choice_and_effort_faults` in [tests/routing/test_routing_strategy.py](../../../tests/routing/test_routing_strategy.py) to verify `D-05` safe candidate default routing (`"low"` on `["low", "high"]`) and `pick_model=Uncertain` hold.
  - Updated 1-RTT main and `/btw` side-routing assertions in [tests/loop/test_loop_routing.py](../../../tests/loop/test_loop_routing.py).
- **Docs & Todo Archival (`T-29-08`):**
  - Synced [docs/ROUTING.md](../../../docs/ROUTING.md) and [README.md](../../../README.md) with Phase 29 behavior (`ROUTE-08..10`).
  - Moved `.planning/todos/pending/2026-11-29-vsr-inspired-routing-and-effort-enhancements.md` to [.planning/todos/done/2026-11-29-vsr-inspired-routing-and-effort-enhancements.md](../../../.planning/todos/done/2026-11-29-vsr-inspired-routing-and-effort-enhancements.md).

## Deviations from Plan

- **[Rule 2 - Static Gate Compliance]** Extracted `_try_1rtt_llm_effort()` in `strands_code_cli/routing/core.py` and split `test_custom_level_falls_back_to_call_2`, `test_project_effort_probabilities_helper`, and `test_snap_effort_choice_helper` in `tests/routing/test_routing.py` so `xenon --max-absolute B` (`CC <= 10`) passes across all modified files.
- **[Rule 1 - Validation Realism]** Updated `test_nyquist_llm_effort_uncertain_stale_choice_and_effort_faults` to use a reasoning-capable candidate ID (`bedrock/anthropic.claude-haiku-4-5-20251001-v1:0`) instead of non-reasoning `"a/1"` because `validate_routed_effort()` inside `_safe_default_effort()` correctly rejects `"low"` on non-reasoning IDs.
- Per orchestrator constraints, `git add` / `git commit` and edits to `STATE.md`, `ROADMAP.md`, and `REQUIREMENTS.md` were omitted so the parent orchestrator can commit `29-03` atomically.

## Verification

All 8 full-repository CI gates passed after the final edit:

- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q` -> `2392 passed, 20 deselected, 1129 warnings in 68.60s (0:01:08)`
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/rig/ tests/cost/test_cost_context.py -q` -> `154 passed, 2 warnings in 9.50s`
- `uv run --group dev ruff check strands_code_cli tests scripts` -> `All checks passed!`
- `uv run --group dev ruff format --check strands_code_cli tests scripts` -> `186 files already formatted`
- `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts` -> exited `0` (`CC <= 10`)
- `uv run --group dev lint-imports` -> `Analyzed 77 files, 312 dependencies.` / `Contracts: 5 kept, 0 broken.`
- `uv lock --check` -> `Resolved 143 packages in 2ms` (exited `0`)
- `test -z "$(git diff ee42ea2 -- strands_code_agent/)"` -> exited `0` (`D-24` intact)

## Self-Check: PASSED

- All modified/created files in `29-03-PLAN.md` and `29-03-SUMMARY.md` exist on disk, `.planning/todos/pending/2026-11-29-vsr-inspired-routing-and-effort-enhancements.md` was moved to `.planning/todos/done/`, zero stubs were found in `git diff strands_code_cli/`, and all 8 full-repo CI gates exited `0` after the final edit.
