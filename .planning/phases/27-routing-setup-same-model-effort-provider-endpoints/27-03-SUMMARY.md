---
phase: 27-routing-setup-same-model-effort-provider-endpoints
plan: "03"
subsystem: routing
tags: [routing, effort, btw, endpoints, openai, docs]
requires:
  - phase: 27-routing-setup-same-model-effort-provider-endpoints
    provides: "effective_api_mode_for() in model/resolve.py and keyless _openrouter_attempt() skip in routing/core.py"
provides:
  - "Unconditional `validate_routed_effort()` checks in `_decide_single_candidate()` and `_evaluate_model_answer()` in `strands_code_cli/routing/core.py` (`D-01`)"
  - "Live same-model routed effort tracking and application (`_active_effort_of()`, `_set_active_effort()`, `_hold_main_pick()`, `_apply_same_model_effort()`, `_apply_pick_for_turn()`, `/btw` `_apply_side_pick()`) plus `effective_api_mode_for()` in `_resolve_side_routed_model()` in `strands_code_cli/loop/routing_hook.py` (`D-01`, `D-04`)"
  - "`_active_effort = None` reset on explicit `/model` switches in `_handle_model_switch_action()` in `strands_code_cli/loop/core.py` (`D-01`)"
  - "Synced `docs/ROUTING.md` and `docs/QUICKSTART.md`, plus archived Phase 27 todos under `.planning/todos/done/`"
affects:
  - strands_code_cli/routing/core.py
  - strands_code_cli/loop/routing_hook.py
  - strands_code_cli/loop/core.py
  - tests/routing/test_routing.py
  - tests/loop/test_loop_routing.py
  - tests/loop/test_btw.py
  - docs/ROUTING.md
  - docs/QUICKSTART.md
  - .planning/todos/done/2026-11-29-fix-routing-and-provider-endpoint-bugs.md
  - .planning/todos/done/2026-11-29-fix-same-model-routed-effort-not-applied.md
tech-stack:
  added: []
  patterns:
    - "Effort-only `apply_switch(agent, pick.model, pick.model, effort=pick.effort)` on same-model effort shifts avoids `convert_history` and `RichHistory.save()` churn while updating `agent._active_effort`"
    - "Shared `_hold_main_pick()` DRY helper standardizes held routing event recording and hold-line emission across cross-model and same-model effort paths"
key-files:
  created:
    - .planning/phases/27-routing-setup-same-model-effort-provider-endpoints/27-03-SUMMARY.md
  modified:
    - strands_code_cli/routing/core.py
    - strands_code_cli/loop/routing_hook.py
    - strands_code_cli/loop/core.py
    - tests/routing/test_routing.py
    - tests/loop/test_loop_routing.py
    - tests/loop/test_btw.py
    - docs/ROUTING.md
    - docs/QUICKSTART.md
    - .planning/todos/done/2026-11-29-fix-routing-and-provider-endpoint-bugs.md
    - .planning/todos/done/2026-11-29-fix-same-model-routed-effort-not-applied.md
decisions:
  - "Extracted `_hold_main_pick()` and `_apply_pick_for_turn()` in `strands_code_cli/loop/routing_hook.py` to avoid duplicating hold-event/print logic and keep `_route_pre_turn()` and `_apply_routed_pick()` at `CC <= 10`"
  - "Added `monkeypatch.setenv('OPENROUTER_API_KEY', 'test-key')` in `tests/loop/test_loop_routing.py`'s autouse `_hermetic_fact_dir` fixture because Plan 27-02 added the keyless skip in `_openrouter_attempt()`, which otherwise short-circuited mocked `decide_via_openrouter` calls in `test_loop_routing.py`"
  - "Aligned `TestEngineChain.test_500_then_success_posts_twice_and_routes` in `tests/routing/test_routing.py` to a single-level `HAIKU` candidate (`levels=['low']`) alongside `NOVA_MICRO` so picking `HAIKU` passes `validate_routed_effort()` while preserving the exact 2-request 500-then-retry assertion"
requirements-completed:
  - ROUTE-04
  - MODEL-10
status: complete
completed: "2026-12-01T21:01:55Z"
---

# Phase 27 Plan 03: Live Same-Model Routed Effort, `/btw` Side Endpoint Parity, Docs Sync & Full Gates Summary

Completed `ROUTE-04` (live same-model routed effort on main turns, single-candidate strategies, and `/btw` side spawns plus unconditional `validate_routed_effort()`), closed the 5th `OPENAI_BASE_URL` + `api_mode: chat` endpoint site in `/btw` (`MODEL-10`), synced user documentation, archived both Phase 27 todos, and verified all full-repo test and static CI gates.

## Summary of Changes
- **Unconditional `validate_routed_effort()` (`D-01`, `T-27-07`):**
  - Removed the `only.id != current_model` and `model_id != current_model` bypasses in `_decide_single_candidate()` and `_evaluate_model_answer()` in [strands_code_cli/routing/core.py](../../../strands_code_cli/routing/core.py) so unsupported efforts on `current_model` hold cleanly instead of reaching provider calls.
- **Live Same-Model Effort & `/btw` `OPENAI_BASE_URL` Parity (`D-01`, `D-04`, `T-27-07`, `T-27-08`):**
  - Added `_active_effort_of()`, `_set_active_effort()`, `_hold_main_pick()`, `_apply_same_model_effort()`, and `_apply_pick_for_turn()` in [strands_code_cli/loop/routing_hook.py](../../../strands_code_cli/loop/routing_hook.py); `_route_pre_turn()` now applies changed effort on `current_model` via effort-only `apply_switch(agent, pick.model, pick.model, effort=pick.effort)` without calling `apply_model_action` or `RichHistory.save()`, while `_apply_routed_pick()` updates `_set_active_effort(agent, pick.effort)`.
  - Updated `_apply_side_pick()` to skip resolve only when `pick.model == current_model and pick.effort == _active_effort_of(kwargs.get("_parent_agent"))`, rebuilding `kwargs["model"]` and setting `kwargs["effort"]` when effort changes.
  - Updated `_resolve_side_routed_model()` to pass `api_mode=effective_api_mode_for(pick.model, base_url=side_base_url, api_mode=kwargs.get("_api_mode"))` so `OPENAI_BASE_URL` + `api_mode: chat` survives `/btw` side-channel routing.
  - Updated `_handle_model_switch_action()` in [strands_code_cli/loop/core.py](../../../strands_code_cli/loop/core.py) to clear `loop_routing_mod._set_active_effort(agent, None)` on explicit `/model` switches.
- **Tests, Docs & Todo Archival (`D-01`..`D-05`):**
  - Aligned the 4 pre-existing tests and added `TestPhase27UnconditionalEffortValidation` in [tests/routing/test_routing.py](../../../tests/routing/test_routing.py), `TestPhase27SameModelEffort` in [tests/loop/test_loop_routing.py](../../../tests/loop/test_loop_routing.py), and `TestPhase27BtwSameModelEffortAndEndpoint` in [tests/loop/test_btw.py](../../../tests/loop/test_btw.py).
  - Synced [docs/ROUTING.md](../../../docs/ROUTING.md) and [docs/QUICKSTART.md](../../../docs/QUICKSTART.md) with Phase 27 `/route setup`, `/route validate`, live same-model effort, `litellm/` gateway key precedence, `OPENAI_BASE_URL` + `api_mode: chat`, `LITELLM_BASE_URL`, and custom-endpoint discovery behavior.
  - Archived both Phase 27 todos via `mv` to [.planning/todos/done/2026-11-29-fix-routing-and-provider-endpoint-bugs.md](../../todos/done/2026-11-29-fix-routing-and-provider-endpoint-bugs.md) and [.planning/todos/done/2026-11-29-fix-same-model-routed-effort-not-applied.md](../../todos/done/2026-11-29-fix-same-model-routed-effort-not-applied.md).

## Deviations from Plan
- **Autouse `OPENROUTER_API_KEY` in `tests/loop/test_loop_routing.py` (`[Rule 3 - Blocking]`):** Plan 27-02 added a keyless skip in `_openrouter_attempt()` (`routing/core.py`), which caused mocked `decide_via_openrouter` tests in `tests/loop/test_loop_routing.py` to short-circuit with `"openrouter engine skipped: OPENROUTER_API_KEY not set"`. Added `monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")` to `_hermetic_fact_dir` in [tests/loop/test_loop_routing.py](../../../tests/loop/test_loop_routing.py) so mocked OpenRouter loop tests execute as intended.
- **Single-level `HAIKU` candidate in `test_500_then_success_posts_twice_and_routes` (`[Rule 1 - Bug]`):** Default `_strategy()` gives `HAIKU` two levels (`["low", "high"]`), which adds a 3rd `pick_effort` HTTP POST when `HAIKU` is selected; scoping `HAIKU` to `levels=["low"]` in that test keeps `validate_routed_effort()` passing while preserving the exact 2-POST retry check.

## Verification
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q` -> `2316 passed, 20 deselected, 1129 warnings in 71.29s (0:01:11)`
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/rig/ tests/cost/test_cost_context.py -q` -> `153 passed, 2 warnings in 11.99s`
- `uv run --group dev ruff check strands_code_cli tests scripts` -> `All checks passed!`
- `uv run --group dev ruff format --check strands_code_cli tests scripts` -> `186 files already formatted`
- `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts` -> exited `0` (`CC <= 10`)
- `uv run --group dev lint-imports` -> `Analyzed 77 files, 309 dependencies.` / `Contracts: 5 kept, 0 broken.`
- `uv lock --check` -> `Resolved 143 packages in 2ms` (exit `0`)
- `test -z "$(git diff ee42ea2 -- strands_code_agent/)"` -> exited `0` (`D-24` clean)

## Self-Check: PASSED
