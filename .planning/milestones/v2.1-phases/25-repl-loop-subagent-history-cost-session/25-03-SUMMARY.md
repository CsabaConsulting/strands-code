---
phase: 25-repl-loop-subagent-history-cost-session
plan: "03"
subsystem: loop-subagent-gate-memory
tags: [subagent, policy-gate, btw, pump, cancel, memory-revise, plan-mode]
requires:
  - "25-01"
  - "25-02"
provides:
  - "Per-invocation `ContextVar` + `in_flight_ids` child REPL isolation in `strands_code_cli/loop/subagent.py` (`LOOP-07`/`D-01`)"
  - "`PolicyGateHandler.register_agent(..., cancel_tag=...)` + `cancel_tag_for()` and `_resolve_child_cancel_tag()` propagating `'btw'` cancel signals to `/btw` subagents, plus deadlock-free `_exit_session_pump()` before `side_pool.shutdown(wait=True)` in `strands_code_cli/loop/core.py` (`LOOP-07`/`D-01`)"
  - "Idempotent `flush_btw_history()` in `_pump_collect_result()` and `_pump_parallel()` `finally:` (Advisory #2), `_flush_pending_btw_usage()` on main-turn error/cancel, `/clear` `_reset_btw_on_clear()`, single-worker `btw.cancel_targets = ()`, `both_running.clear()`, and `_invoke_single_worker` `KeyboardInterrupt` cancel propagation across `loop/pump.py` and `loop/core.py` (`LOOP-07`/`D-01`)"
  - "`_boundary_revise_seed()`, `_handle_review_decision()`, empty-instruction fail-closed guards, `ReviseState.proposal_id` + `CurateQueue.resolve_revised()` accept-only resolution, and `if failed:` returning `(current_model, False)` in `_run_routed_attachment_turn()` across `loop/memory_review.py`, `memory/memory_modes.py`, and `loop/core.py` (`LOOP-08`/`D-02`)"
affects:
  - strands_code_cli/loop/subagent.py
  - strands_code_cli/policy/policy_gate.py
  - strands_code_cli/loop/pump.py
  - strands_code_cli/loop/memory_review.py
  - strands_code_cli/loop/core.py
  - strands_code_cli/memory/memory_modes.py
  - tests/entry/test_subagent.py
  - tests/policy/test_policy_gate.py
  - tests/loop/test_btw.py
  - tests/loop/test_loop_cancel.py
  - tests/loop/test_plan_cancel.py
  - tests/memory/test_memory_curate.py
  - .planning/todos/done/2026-11-29-fix-loop-history-and-cost-bugs.md
  - .planning/STATE.md
  - .planning/phases/25-repl-loop-subagent-history-cost-session/25-VALIDATION.md
tech-stack:
  added: []
  patterns:
    - "`ContextVar` `active_slot` + `in_flight_ids` in `build_cli_subagent()` isolate parallel sibling and depth-2 nested Monty REPLs without breaking 2-arg `_wrap_subagent_cleanup()` callers or `tool._close_children()`"
    - "`PolicyGateHandler._cancel_tags` separates display tag (`'subagent'`) from broker cancel channel (`'btw'`), and `_close_loop_session()` exits `session_pump` before joining `side_pool`"
    - "Idempotent `flush_btw_history()` tracks flushed entry object IDs (intersected with live `btw.pending`) so both `_pump_collect_result` and `_pump_parallel` `finally:` can safely flush even after a second `KeyboardInterrupt` in `_pump_drain_side_for_cancel`"
    - "`CurateQueue.resolve_revised()` removes revised proposals solely on accept in `consume_revise_turn()`, preserving pending state across arm, iterate, revert, EOF, interrupt, and failure"
key-files:
  created:
    - .planning/phases/25-repl-loop-subagent-history-cost-session/25-03-SUMMARY.md
    - .planning/todos/done/2026-11-29-fix-loop-history-and-cost-bugs.md
  modified:
    - strands_code_cli/loop/subagent.py
    - strands_code_cli/policy/policy_gate.py
    - strands_code_cli/loop/pump.py
    - strands_code_cli/loop/memory_review.py
    - strands_code_cli/loop/core.py
    - strands_code_cli/memory/memory_modes.py
    - tests/entry/test_subagent.py
    - tests/policy/test_policy_gate.py
    - tests/loop/test_btw.py
    - tests/loop/test_loop_cancel.py
    - tests/loop/test_plan_cancel.py
    - tests/memory/test_memory_curate.py
    - .planning/STATE.md
    - .planning/phases/25-repl-loop-subagent-history-cost-session/25-VALIDATION.md
decisions:
  - "Applied Advisory #2 from `25-PLAN-CHECK.md` by making `flush_btw_history()` idempotent via `_flushed_history_ids` intersected with live `btw.pending` and calling it in both `_pump_collect_result()` and `_pump_parallel()` `finally:`"
  - "Extracted helper functions (`_resolve_child_cancel_tag`, `_attach_child_gate_state`, `_track_resumed_child`, `_close_finished_children`, `_handle_single_worker_interrupt`, `_apply_chosen_cancel_targets`, `_pump_until_main_done`, `_exit_session_pump`, `_flush_pending_btw_usage`, `_handle_turn_attempt_exception`, `_reset_btw_on_clear`, `_handle_review_decision`, `_apply_accepted_revision`, `_boundary_revise_seed`) so every modified function and test stays at `CC <= 10` (`xenon --max-absolute B`)"
requirements-completed:
  - LOOP-07
  - LOOP-08
status: complete
metrics:
  tasks: 4
  commits: 0
  plan_head_before: ed5041e54a6912d1d7bfe6a5011de6c95f8c22b5
  completed: "2026-11-30T11:17:00Z"
---

# Phase 25 Plan 03: Subagent Lifetimes, `/btw` Cancel/Flush/Exit Ordering, Memory Revise & Plan Failure Hygiene Summary

**Closed `LOOP-07` and `LOOP-08` across `loop/subagent.py`, `policy/policy_gate.py`, `loop/pump.py`, `loop/memory_review.py`, `memory/memory_modes.py`, and `loop/core.py` in strict RED -> GREEN TDD order (`T1` tracer first), archived the Phase 25 todo, marked `25-VALIDATION.md` compliant, and passed all repository test, rig, lint, complexity, `import-linter`, lockfile, and `D-24` gates.**

## Tasks Executed

### Task 1 (`tracer`, TDD): Per-invocation subagent Monty cleanup, `/btw` subagent cancel inheritance & deadlock-free `_close_loop_session` (`LOOP-07`, `D-01`)
- **RED:** Added `test_btw_subagent_inherits_btw_cancel_tag_to_depth_2` and `test_subagent_stream_cleanup_isolates_parallel_siblings_and_nested_children` (`tests/entry/test_subagent.py`), `test_register_agent_cancel_tag_propagates_btw_cancel_to_subagent_wait` (`tests/policy/test_policy_gate.py`), and `test_close_loop_session_exits_pump_before_side_pool_shutdown_with_btw_subagent` (`tests/loop/test_loop_cancel.py`). Confirmed all 4 failed before implementation.
- **GREEN:**
  - `strands_code_cli/policy/policy_gate.py`: Added `_cancel_tags`, `register_agent(..., cancel_tag=...)`, `cancel_tag_for()`, cleanup in `_cleanup_agent_id()` / `unregister_agent()`, and `cancel_tag`-aware `_prompt_user()` / `_evaluate_act_call()`.
  - `strands_code_cli/loop/subagent.py`: Extracted `_resolve_child_cancel_tag()` / `_attach_child_gate_state()`, and wired `ContextVar` `active_slot` + `in_flight_ids` with `_track_resumed_child()` and `_close_finished_children()` inside `build_cli_subagent()` / `_wrap_subagent_cleanup()` while preserving 2-arg `_wrap_subagent_cleanup` compatibility and `tool._close_children`.
  - `strands_code_cli/loop/core.py`: Stored `session_cancel` in `_boot_loop_session()` and extracted `_exit_session_pump()` so `_close_loop_session()` signals `session_cancel`, unregisters `"btw"`, and exits `session_pump` before calling `side_pool.shutdown(wait=True)`.
  - Verified tracer end-to-end (`86 passed`, `xenon` passed) before expanding to Task 2.

### Task 2 (`auto`, TDD): Flush `btw.pending` on main-turn error/cancel, wipe on `/clear`, and fix cancel-flag hygiene (`LOOP-07`, `D-01`)
- **RED:** Added `TestBtwErrorCancelAndClearHygiene` (`test_btw_pending_flushes_on_main_error`, `test_btw_pending_flushes_on_main_cancel_and_second_drain_interrupt`, `test_clear_reply_wipes_btw_pending_and_stale_side_state`) in `tests/loop/test_btw.py` and `test_single_worker_interrupt_clears_stale_cancel_targets_and_pump_clears_both_running` + `test_invoke_single_worker_sets_cancel_event_on_keyboard_interrupt` in `tests/loop/test_loop_cancel.py`. Confirmed all 5 failed before implementation.
- **GREEN:**
  - `strands_code_cli/loop/pump.py`: Added idempotent `flush_btw_history()` called in `_pump_collect_result()` `finally:` and `_pump_parallel()` `finally:` (Advisory #2), extracted `_handle_single_worker_interrupt()` (clearing `btw.cancel_targets = ()`), `_apply_chosen_cancel_targets()`, and `_pump_until_main_done()`, and wrapped `_pump_parallel()` in `try ... finally:` clearing `both_running` (without importing `loop/core.py` or referencing `stint`/`swap_for_code_turn`).
  - `strands_code_cli/loop/core.py`: Propagated `cancel_event.set()` + `_cancel_agent_background_tasks(agent)` on `KeyboardInterrupt` in `_invoke_single_worker()`, extracted `_flush_pending_btw_usage()` and `_handle_turn_attempt_exception()` in `_run_turn_attempts()`, and added `_reset_btw_on_clear()` wired through `_next_agent_turn()` -> `_handle_prefill_or_reply()` -> `_handle_reply_action()` on `/clear`.
  - Verified `230 passed`, `xenon`, and `lint-imports` (`5 kept, 0 broken`).

### Task 3 (`auto`, TDD): Boundary memory `revise` seeding, empty-instruction guard, accept-only `CurateQueue` removal & failed Plan-mode hygiene (`LOOP-08`, `D-02`)
- **RED:** Added `TestBoundaryReviseAndQueueResolution` (`test_boundary_revise_seeds_from_proposal_body_and_combines_existing_section`, `test_boundary_revise_rejects_empty_instruction_and_keeps_proposal_pending`, `test_boundary_revise_iterate_and_revert_keep_proposal_pending`, `test_boundary_revise_accept_removes_proposal_from_curate_queue`) in `tests/memory/test_memory_curate.py` and `test_failed_plan_turn_arms_no_approve` in `tests/loop/test_plan_cancel.py`. Confirmed failures before implementation.
- **GREEN:**
  - `strands_code_cli/memory/memory_modes.py`: Added `proposal_id` tracking on `ReviseState` across `arm`/`disarm` and `CurateQueue.resolve_revised()`.
  - `strands_code_cli/loop/memory_review.py`: Extracted `_handle_review_decision()` (rejecting empty revise instructions), `_boundary_revise_seed()` (seeding from `proposal.body` or existing section + labeled proposed draft), `_apply_accepted_revision()`, and wired `curate_queue` through `_drain_revise_rounds()` -> `consume_revise_turn()` so proposals resolve solely on accept.
  - `strands_code_cli/loop/core.py`: Forwarded `curate_queue=curate_queue` in `_consume_followup_rounds()` and changed `if failed:` in `_run_routed_attachment_turn()` to return `(current_model, False)` so failed Plan-mode turns never arm `mode.pending_plan = True`.
  - Updated `test_loop_wires_revise_consumer` in `tests/memory/test_memory_curate.py`. Verified `114 passed` and `xenon` green.

### Task 4 (`auto`): Archive todo, update `STATE.md` / `25-VALIDATION.md`, and run complete CI sweep
- Archived `.planning/todos/pending/2026-11-29-fix-loop-history-and-cost-bugs.md` -> `.planning/todos/done/2026-11-29-fix-loop-history-and-cost-bugs.md`.
- Updated `.planning/STATE.md` (`Pending Todos`, `Current Position`, `Progress`, `Session Continuity`) and `.planning/phases/25-repl-loop-subagent-history-cost-session/25-VALIDATION.md` (`status: complete`, `nyquist_compliant: true`, all 9 rows `✅ green`).

## Deviations from Plan

### Orchestrator Commit Delegation
- Per Wave 2 execution constraints, `git add` and `git commit` were omitted (`commits: 0` against `ed5041e54a6912d1d7bfe6a5011de6c95f8c22b5`) so the parent orchestrator performs the Wave 2 commit after verifying all gates.

### Advisory #2 & Complexity Decomposition (within plan scope)
- Applied Advisory #2 from `25-PLAN-CHECK.md` by implementing idempotent object-ID tracking in `flush_btw_history()` and invoking it in `_pump_parallel()`'s `finally:` block as well as `_pump_collect_result()`.
- Extracted small single-purpose helpers across `loop/subagent.py`, `loop/pump.py`, `loop/memory_review.py`, and `loop/core.py` to keep cyclomatic complexity `CC <= 10` (`xenon --max-absolute B`).

## Verification Outputs

Executed after the final code edit:
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q` -> `2243 passed, 20 deselected, 1129 warnings in 70.27s`
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/rig/ -q` -> `53 passed in 0.28s`
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/cost/test_cost_context.py -k "TestLoopUsageWiring" -q` -> `6 passed, 92 deselected in 2.31s`
- `uv run --group dev ruff check strands_code_cli tests scripts` -> `All checks passed!`
- `uv run --group dev ruff format --check strands_code_cli tests scripts` -> `186 files already formatted`
- `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts` -> exited `0` (`CC <= 10`)
- `uv run --group dev lint-imports` -> `Analyzed 77 files, 306 dependencies. ... Contracts: 5 kept, 0 broken.`
- `uv lock --check` -> `Resolved 143 packages in 2ms` (exit `0`)
- `git diff ee42ea2 -- strands_code_agent/` -> empty (`D-24` preserved)

## Self-Check: PASSED
- All 6 source files (`loop/subagent.py`, `policy/policy_gate.py`, `loop/pump.py`, `loop/memory_review.py`, `loop/core.py`, `memory/memory_modes.py`), 6 test files, `STATE.md`, `25-VALIDATION.md`, `todos/done/2026-11-29-fix-loop-history-and-cost-bugs.md`, and `25-03-SUMMARY.md` are verified on disk.
- All 2,243 default tests, 53 rig tests, restricted-module hygiene tests, `ruff`, `xenon`, `lint-imports`, `uv lock --check`, and `D-24` checks passed after final code edit.
