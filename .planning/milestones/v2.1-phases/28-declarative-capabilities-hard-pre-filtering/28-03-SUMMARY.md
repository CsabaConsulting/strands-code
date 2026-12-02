---
phase: 28-declarative-capabilities-hard-pre-filtering
plan: "03"
subsystem: routing
tags: [routing, pre-filtering, modalities, context-window, effort, meta, btw, attachments]
requires:
  - phase: 28-declarative-capabilities-hard-pre-filtering
    provides: "Declarative capability table, split supports_images()/supports_documents(), declared_effort_levels(), OpenAI MODEL_LIMITS, and zero-file-read inspect_turn_attachments() (`28-01`, `28-02`)"
provides:
  - "Meta effort bypass closure (`declared_effort_levels()` before `_harness_provider_supports_effort()` in `_effort_supported_by_target()`), `RoutingTurnSignals`, `_candidate_exclusion_reason()`, `_zero_survivors_reason()`, `filter_viable_candidates()`, and pre-filtered `decide()` in `strands_code_cli/routing/core.py` (`D-01`, `D-03`, `D-04`)"
  - "Split `supports_images()` / `supports_documents()` rejection via `_unsupported_binary_names()` inside `prepare_turn_prompt()` in `strands_code_cli/dispatch/attachments.py` (`D-01`)"
  - "Main-turn `_build_main_turn_signals()` & `/btw` context-only `_build_side_turn_signals()` wired into `_route_pre_turn()`, `_decide_routed_pick()`, `_route_side_spawn()`, `_decide_side_pick()`, and `strands_code_cli/loop/core.py` (`D-03`, `D-05`)"
  - "Split `allow_images` / `allow_documents` support in `_convert_fork_block()`, `_fork_message_content()`, `fork_btw_history()`, and `build_btw_agent()` in `strands_code_cli/loop/btw.py` (`D-01`)"
  - "Phase 28 regression coverage across `tests/routing/test_routing.py`, `tests/loop/test_loop_routing.py`, `tests/loop/test_btw.py`, `tests/ui/test_attachments.py`, and synced `docs/ROUTING.md`"
affects:
  - strands_code_cli/routing/core.py
  - strands_code_cli/dispatch/attachments.py
  - strands_code_cli/loop/routing_hook.py
  - strands_code_cli/loop/core.py
  - strands_code_cli/loop/btw.py
  - tests/routing/test_routing.py
  - tests/loop/test_loop_routing.py
  - tests/loop/test_btw.py
  - tests/ui/test_attachments.py
  - docs/ROUTING.md
tech-stack:
  added: []
  patterns:
    - "Deterministic pre-filtering before `build_model_question()`: modality fit via `supports_images()`/`supports_documents()` and `80%` (`AUTO_COMPACT_PCT`) context fit via `window_for()` (fail-open when `window_for()` returns `None`), delegating 1 survivor to `_decide_single_candidate()` and holding 0 survivors with `engine='filter'`"
    - "Layer 2 -> Layer 3/7 signal wiring: `loop/routing_hook.py` calls `dispatch/attachments.py:inspect_turn_attachments()` and `cost/cost_context.py:estimate_messages_tokens()` while keeping `routing/core.py` decoupled via `RoutingTurnSignals`"
key-files:
  created:
    - .planning/phases/28-declarative-capabilities-hard-pre-filtering/28-03-SUMMARY.md
  modified:
    - strands_code_cli/routing/core.py
    - strands_code_cli/dispatch/attachments.py
    - strands_code_cli/loop/routing_hook.py
    - strands_code_cli/loop/core.py
    - strands_code_cli/loop/btw.py
    - tests/routing/test_routing.py
    - tests/loop/test_loop_routing.py
    - tests/loop/test_btw.py
    - tests/ui/test_attachments.py
    - docs/ROUTING.md
decisions:
  - "Extracted `_candidate_exclusion_reason()`, `_zero_survivors_reason()`, `_unsupported_binary_names()`, `_build_main_turn_signals()`, and `_build_side_turn_signals()` to keep every function at `CC <= 10` (`xenon --max-absolute B`) and preserve backward-compatible keyword defaults for all existing `_route_pre_turn()`, `_route_side_spawn()`, `decide()`, and `fork_btw_history()` callers"
  - "Left `git add` / `git commit` to the parent orchestrator per Wave 2 execution constraints"
requirements-completed:
  - ROUTE-06
  - ROUTE-07
status: complete
completed: "2026-12-01T23:55:30Z"
---

# Phase 28 Plan 03: Hard Modality/Context Pre-Filtering, Meta Bypass Closure & Loop/`/btw` Wiring (`ROUTE-06`, `ROUTE-07`) Summary

Completed Phase 28 Wave 2 by closing the Meta effort validation bypass, adding deterministic modality and `80%` context-window pre-filtering in `routing/core.py:decide()`, splitting image vs document checks in `dispatch/attachments.py` and `loop/btw.py`, wiring main-turn and `/btw` signals through `loop/routing_hook.py` and `loop/core.py`, adding regression tests, and syncing `docs/ROUTING.md`.

## Summary of Changes
- **Meta Effort Bypass Closure & Deterministic Pre-Filtering (`strands_code_cli/routing/core.py`):**
  - Replaced `openai_supported_efforts` with `declared_effort_levels` in `_effort_supported_by_target()`, closing the `prov_cfg is None -> True` bypass on `meta/...` while honoring OpenAI specs and `~/.config/strands-code/model-capabilities.yaml` `effort_levels` overrides (`D-01`, `T-28-06`).
  - Added `RoutingTurnSignals`, `_candidate_exclusion_reason()`, `_zero_survivors_reason()`, and `filter_viable_candidates()` (`D-03`, `D-04`, `T-28-07`), excluding candidates failing `supports_images()`, `supports_documents()`, or `estimated_tokens >= (AUTO_COMPACT_PCT / 100.0) * window` (failing open when `window_for()` returns `None`).
  - Updated `decide()` to pre-filter before `build_model_question()`, holding with `(None, "filter", (0, 0, None), reject_reason)` on 0 survivors (zero engine calls) and delegating 1 survivor to `_decide_single_candidate()` (skipping `pick_model`).
- **Split Image/Document Gates (`strands_code_cli/dispatch/attachments.py`, `strands_code_cli/loop/btw.py`):**
  - Added `_unsupported_binary_names()` in `strands_code_cli/dispatch/attachments.py` and wired it into `prepare_turn_prompt()` using `supports_images()` and `supports_documents()` separately (`D-01`).
  - Threaded `allow_images` and `allow_documents` through `_convert_fork_block()`, `_fork_message_content()`, and `fork_btw_history()`, and wired `supports_images(target_id)` / `supports_documents(target_id)` into `build_btw_agent()` in `strands_code_cli/loop/btw.py` (`D-01`).
- **Main-Turn & `/btw` Signal Wiring (`strands_code_cli/loop/routing_hook.py`, `strands_code_cli/loop/core.py`):**
  - Added `_build_main_turn_signals()` (combining `inspect_turn_attachments()` zero-file-read signals, `estimate_messages_tokens(agent.messages)`, and `len(ask_text) // 4`) and `_build_side_turn_signals()` (`estimate_messages_tokens(history) + len(question) // 4`, with `needs_images=False, needs_documents=False`) in `strands_code_cli/loop/routing_hook.py`, threaded into `_decide_routed_pick()`, `_route_pre_turn()`, `_decide_side_pick()`, and `_route_side_spawn()` (`D-03`, `D-05`).
  - Updated `strands_code_cli/loop/core.py` (`_btw_context_for()` and `_run_routed_attachment_turn()`) to pass `history=list(history)` into `_route_side_spawn()` and `raw_text=text, scan_attachments=scan_attachments` into `_route_pre_turn()`.
- **Tests & Documentation:**
  - Added `TestPhase28MetaEffortAndHardPreFilter` in `tests/routing/test_routing.py`, `TestPhase28PreTurnFiltering` in `tests/loop/test_loop_routing.py`, `TestPhase28BtwContextFilterAndSplitMedia` in `tests/loop/test_btw.py`, and `test_prepare_turn_prompt_splits_image_and_document_on_meta_muse` in `tests/ui/test_attachments.py`.
  - Updated `docs/ROUTING.md` to document declarative `model-capabilities.yaml` overrides (`images`, `documents`, `effort_levels`), deterministic modality + `80%` context pre-filtering, 1-survivor / 0-survivor `engine: filter` holds, and `/btw` context-only scoping.

## Deviations from Plan
- None — plan executed as specified (commits deferred to the parent orchestrator per execution constraints).

## Verification
All 8 full-repo verification gates ran and passed after final edits:
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q` -> `2351 passed, 20 deselected, 1129 warnings in 66.92s (0:01:06)` (exit `0`)
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/rig/ tests/cost/test_cost_context.py -q` -> `154 passed, 2 warnings in 8.27s` (exit `0`)
- `uv run --group dev ruff check strands_code_cli tests scripts` -> `All checks passed!` (exit `0`)
- `uv run --group dev ruff format --check strands_code_cli tests scripts` -> `186 files already formatted` (exit `0`)
- `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts` -> exited `0` (`CC <= 10`)
- `uv run --group dev lint-imports` -> `Analyzed 77 files, 312 dependencies.` / `Contracts: 5 kept, 0 broken.` (exit `0`)
- `uv lock --check` -> `Resolved 143 packages in 2ms` (exit `0`)
- `test -z "$(git diff ee42ea2 -- strands_code_agent/)"` -> exited `0` (`D-24` intact)

## Self-Check: PASSED
- All 10 modified files and `.planning/phases/28-declarative-capabilities-hard-pre-filtering/28-03-SUMMARY.md` exist on disk, `git diff ee42ea2 -- strands_code_agent/` is empty, and all 8 CI gates passed after the final edit.
