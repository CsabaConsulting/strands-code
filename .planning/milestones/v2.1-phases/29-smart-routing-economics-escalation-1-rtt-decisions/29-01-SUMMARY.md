---
phase: 29-smart-routing-economics-escalation-1-rtt-decisions
plan: "01"
subsystem: routing
tags: [routing, saar, prefix-cache, switch-margin, escalation, loop, btw]
requires: []
provides:
  - "`DEFAULT_SWITCH_MARGIN = 0.0`, `switch_margin` in `_TOP_LEVEL_KEYS`, `RoutingStrategy.switch_margin`, and `_parse_strategy()` knob parsing in `strands_code_cli/routing/strategy.py` (`D-02`)"
  - "`switch_margin` `0.0..1.0` validation and `(default)` reporting in `strands_code_cli/routing/validate.py:_validate_knobs()` (`D-02`)"
  - "`WARM_CACHE_TTL_SECONDS`, `WARM_CACHE_MIN_TOKENS`, `is_warm_prefix_cache()`, `_turn_cost_estimate()`, history-aware `route_cost_delta()`, `format_routed_line(..., context_tokens, warm)`, and Turn-1-omitted `prev_*` escalation metadata in `strands_code_cli/routing/questions.py` (`D-01`, `D-02`, `D-03`)"
  - "SAAR `gate_model()`, `_effective_candidate_cost()`, `_warm_switch_margin_hold()`, `_saar_tie_winner()`, `_gate_from_signals()`, `_state_from_signals()`, and extended `RoutingTurnSignals` in `strands_code_cli/routing/core.py` (`D-01`, `D-02`, `D-03`)"
  - "`turn_outcome` signal extraction (`_signal_turn_outcome()`, `_note_cost_context()`) and forwarding across `_build_main_turn_signals()`, `_build_side_turn_signals()`, `_print_routed_note()`, `_route_pre_turn()`, and `_route_side_spawn()` in `strands_code_cli/loop/routing_hook.py` (`D-01`, `D-02`, `D-03`)"
  - "`st['turn_outcome']` lifecycle (`_new_turn_outcome()`, `_reset_turn_outcome()`, `_record_turn_outcome()`, `_snapshot_turn_outcome()`) across `_boot_loop_session()`, `_btw_context_for()`, `_handle_reply_action()`, `_handle_model_switch_action()`, `_run_routed_attachment_turn()`, and `run_loop()` in `strands_code_cli/loop/core.py` (`D-01`, `D-03`)"
affects:
  - strands_code_cli/routing/strategy.py
  - strands_code_cli/routing/validate.py
  - strands_code_cli/routing/questions.py
  - strands_code_cli/routing/core.py
  - strands_code_cli/loop/routing_hook.py
  - strands_code_cli/loop/core.py
  - tests/routing/test_routing_strategy.py
  - tests/routing/test_routing.py
  - tests/loop/test_loop_routing.py
  - tests/loop/test_btw.py
tech-stack:
  added: []
  patterns:
    - "SAAR warm prefix-cache economics: activated iff `0.0 <= now - last_turn_monotonic <= 300.0` AND `context_tokens >= 4096` (`is_warm_prefix_cache()`), pricing `current_model` with `cache_read_tokens` vs cold switches with `cache_write_tokens` via `cost_for()`"
    - "Restricted-module hygiene & complexity discipline: extracted small helpers (`_is_warm_saar`, `_saar_challengers`, `_cheaper_challenger`, `_tie_reason_tag`, `_gate_from_signals`, `_state_from_signals`, `_signal_turn_outcome`, `_note_cost_context`, `_snapshot_turn_outcome`) keeping `CC <= 10` (`xenon --max-absolute B`), `lint-imports` (`5/5`), and zero `os.environ`/restricted words"
key-files:
  created:
    - .planning/phases/29-smart-routing-economics-escalation-1-rtt-decisions/29-01-SUMMARY.md
  modified:
    - strands_code_cli/routing/strategy.py
    - strands_code_cli/routing/validate.py
    - strands_code_cli/routing/questions.py
    - strands_code_cli/routing/core.py
    - strands_code_cli/loop/routing_hook.py
    - strands_code_cli/loop/core.py
    - tests/routing/test_routing_strategy.py
    - tests/routing/test_routing.py
    - tests/loop/test_loop_routing.py
    - tests/loop/test_btw.py
decisions:
  - "Used `time.monotonic()` in `_record_turn_outcome()` rather than the cancel-specific `from time import monotonic` binding in `loop/core.py` so tests monkeypatching `loop_mod.monotonic` with short finite iterators (`test_plan_cancel.py`) are unaffected"
  - "Kept `_select_model_from_result()` and `_run_chain()` at `CC=10` by extracting `_gate_from_signals()` and `_state_from_signals()` with zero inline ternary branches in `routing/core.py`"
  - "Preserved backward-compatible default kwargs on `gate_model()`, `route_cost_delta()`, `format_routed_line()`, `build_decision_state()`, `_route_pre_turn()`, `_route_side_spawn()`, `_handle_reply_action()`, `_handle_model_switch_action()`, and `_run_routed_attachment_turn()`"
requirements-completed:
  - ROUTE-08
  - ROUTE-09
status: complete
completed: "2026-12-02T05:59:26Z"
---

# Phase 29 Plan 01: SAAR Prefix-Cache Economics, `switch_margin`, Escalation State & Loop Wiring (`ROUTE-08`, `ROUTE-09`) Summary

Delivered session-aware SAAR prefix-cache economics, optional `switch_margin` hysteresis, history-aware `route_cost_delta()`, and privacy-safe `prev_*` escalation metadata across `routing/` and `loop/`, including read-only `/btw` snapshots and `/clear` / `/model` resets (`ROUTE-08`, `ROUTE-09`, `D-01`–`D-03`).

## Summary of Changes
- **`switch_margin` schema & `/route validate` (`D-02`, `T-29-02`):**
  - Added `DEFAULT_SWITCH_MARGIN = 0.0`, `"switch_margin"` in `_TOP_LEVEL_KEYS`, `RoutingStrategy.switch_margin`, and `_parse_knob(..., "switch_margin", DEFAULT_SWITCH_MARGIN)` in [strands_code_cli/routing/strategy.py](../../../strands_code_cli/routing/strategy.py).
  - Added `("switch_margin", DEFAULT_SWITCH_MARGIN)` validation in `_validate_knobs()` in [strands_code_cli/routing/validate.py](../../../strands_code_cli/routing/validate.py).
- **Warm prefix-cache gate, `route_cost_delta()`, SAAR `gate_model()`, & `build_decision_state()` (`D-01`, `D-02`, `D-03`, `T-29-01`, `T-29-02`):**
  - Added `WARM_CACHE_TTL_SECONDS = 300.0`, `WARM_CACHE_MIN_TOKENS = 4096`, `is_warm_prefix_cache()`, `_turn_cost_estimate()`, history-aware `route_cost_delta(..., context_tokens=0, warm=False)`, `format_routed_line(..., context_tokens=0, warm=False)`, and `build_decision_state(..., prev_model=None, prev_effort=None, prev_turn_failed=False, consecutive_failures=0)` (omitting `prev_*` on Turn 1 and bounding `prev_model[:200]` / `prev_effort[:50]` thereafter) in [strands_code_cli/routing/questions.py](../../../strands_code_cli/routing/questions.py).
  - Extended `RoutingTurnSignals` with `context_tokens`, `warm_cache`, `prev_model`, `prev_effort`, `prev_turn_failed`, and `consecutive_failures`, added `_is_warm_saar()`, `_effective_candidate_cost()`, `_warm_switch_margin_hold()`, `_saar_challengers()`, `_cheaper_challenger()`, `_tie_reason_tag()`, `_saar_tie_winner()`, `_gate_from_signals()`, and `_state_from_signals()`, updated `gate_model()`, and threaded `signals` through `decide()`, `_decide_single_candidate()`, `_run_chain()`, `_evaluate_model_answer()`, and `_select_model_from_result()` in [strands_code_cli/routing/core.py](../../../strands_code_cli/routing/core.py).
- **Loop & `/btw` `turn_outcome` lifecycle (`D-01`, `D-03`, `T-29-01`, `T-29-03`):**
  - Added `_signal_turn_outcome()` and `_note_cost_context()`, split `history_tokens` from `estimated` in `_build_main_turn_signals()` and `_build_side_turn_signals()`, and forwarded `turn_outcome` / `signals` through `_route_pre_turn()`, `_print_routed_note()`, and `_route_side_spawn()` in [strands_code_cli/loop/routing_hook.py](../../../strands_code_cli/loop/routing_hook.py).
  - Added `_new_turn_outcome()`, `_reset_turn_outcome()`, `_record_turn_outcome()`, and `_snapshot_turn_outcome()`, wired `st["turn_outcome"]` in `_boot_loop_session()`, `_btw_context_for()` (read-only snapshot copy), `_handle_reply_action()` (`/clear` full reset), `_handle_model_switch_action()` (`/model` reset), `_handle_prefill_or_reply()`, `_next_agent_turn()`, `_run_routed_attachment_turn()` (leaving attachment holds untouched, incrementing `consecutive_failures` on `failed=True`, resetting on success and setting `last_turn_monotonic`), and `run_loop()` in [strands_code_cli/loop/core.py](../../../strands_code_cli/loop/core.py).
- **Tests (`ROUTE-08`, `ROUTE-09`):**
  - Updated `TestRouteValidate.test_knob_defaults_reported` / `test_explicit_knobs_reported` and added `TestPhase29SwitchMarginSchemaAndValidation` in [tests/routing/test_routing_strategy.py](../../../tests/routing/test_routing_strategy.py).
  - Added `TestPhase29SaarEconomicsAndEscalationState` in [tests/routing/test_routing.py](../../../tests/routing/test_routing.py).
  - Added `TestPhase29TurnOutcomeAndWarmRouting` in [tests/loop/test_loop_routing.py](../../../tests/loop/test_loop_routing.py).
  - Added `TestPhase29BtwReadOnlyEscalationSnapshot` in [tests/loop/test_btw.py](../../../tests/loop/test_btw.py).

## Deviations from Plan
- [Rule 1 - Test Alignment] Updated `TestRouteValidate.test_explicit_knobs_reported` in `tests/routing/test_routing_strategy.py` to also set `switch_margin: 0.05` (alongside `tie_margin` and `confidence_threshold`), because `/route validate` now reports `switch_margin: 0.0 (default)` when omitted and that test asserts `"(default)" not in text`.
- Per orchestrator instructions for parallel Wave 1 execution, `git add` / `git commit` were omitted so the parent orchestrator can commit `29-01` and `29-02` atomically.

## Verification
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/routing/test_routing_strategy.py tests/routing/test_routing.py tests/loop/test_loop_routing.py tests/loop/test_btw.py tests/cost/test_cost_context.py -q` -> `598 passed, 7 deselected, 2 warnings in 15.70s`
- `uv run --group dev ruff check strands_code_cli/routing/strategy.py strands_code_cli/routing/validate.py strands_code_cli/routing/questions.py strands_code_cli/routing/core.py strands_code_cli/loop/routing_hook.py strands_code_cli/loop/core.py tests/routing/test_routing_strategy.py tests/routing/test_routing.py tests/loop/test_loop_routing.py tests/loop/test_btw.py` -> `All checks passed!`
- `uv run --group dev ruff format --check strands_code_cli/routing/strategy.py strands_code_cli/routing/validate.py strands_code_cli/routing/questions.py strands_code_cli/routing/core.py strands_code_cli/loop/routing_hook.py strands_code_cli/loop/core.py tests/routing/test_routing_strategy.py tests/routing/test_routing.py tests/loop/test_loop_routing.py tests/loop/test_btw.py` -> `10 files already formatted`
- `uv run --group dev xenon --max-absolute B strands_code_cli/routing/strategy.py strands_code_cli/routing/validate.py strands_code_cli/routing/questions.py strands_code_cli/routing/core.py strands_code_cli/loop/routing_hook.py strands_code_cli/loop/core.py tests/routing/test_routing_strategy.py tests/routing/test_routing.py tests/loop/test_loop_routing.py tests/loop/test_btw.py` -> exited `0` (`CC <= 10`)
- `uv run --group dev lint-imports` -> `Analyzed 77 files, 312 dependencies.` / `Contracts: 5 kept, 0 broken.`
- `test -z "$(git diff ee42ea2 -- strands_code_agent/)"` -> exited `0` (`D-24` intact)

## Self-Check: PASSED
- All 10 modified files and `29-01-SUMMARY.md` exist on disk, zero stubs found in modified diffs, and all targeted `pytest`, `ruff check`, `ruff format --check`, `xenon`, `lint-imports`, and `D-24` checks exited `0` after the final edit.
