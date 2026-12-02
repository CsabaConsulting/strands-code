---
phase: 25-repl-loop-subagent-history-cost-session
plan: "02"
subsystem: model-history-and-btw
tags: [history, media-conversion, reasoning, role-alternation, btw]
requires: []
provides:
  - "Shared `convert_media_block()`, `_convert_tool_result_block()`, and `_canonical_tool_result()` in `strands_code_cli/model/history.py` (`HIST-01`/`D-04`)"
  - "Strict `reasoningText['signature']` / non-string `text` hardening in `_convert_reasoning_block()` and empty-message omission + gap role merge (`_append_or_merge_converted`) in `strands_code_cli/model/history.py` (`HIST-01`/`D-04`)"
  - "Media-aware `/btw` fork (`fork_btw_history(..., allow_media=...)`, `_convert_fork_summary`, `_btw_target_id`, `build_btw_agent`) in `strands_code_cli/loop/btw.py` delegating to `convert_media_block()` and `supports_media()` (`HIST-01`/`D-04`)"
affects:
  - strands_code_cli/model/history.py
  - strands_code_cli/loop/btw.py
  - tests/model/test_model_switch.py
  - tests/loop/test_btw.py
tech-stack:
  added: []
  patterns:
    - "Shared `convert_media_block()` in `model/history.py` reused by both `convert_history()` and `loop/btw.py:_convert_fork_block()` for top-level and nested `toolResult['content']` media placeholder conversion"
    - "`_canonical_tool_result()` mirrors nested `toolResult` media/placeholder stripping so `canonical_prefix_hash()` stays invariant across switch-back"
    - "`_append_or_merge_converted()` drops empty converted messages and merges adjacent same-role turns across a dropped-message gap without altering pre-existing same-role boundaries"
    - "`_btw_target_id()` preserves string refs and falls back through `model_id_of(resolved_model, '') or model_id_of(raw_model, '')` for `SimpleNamespace()` test doubles"
key-files:
  created:
    - .planning/phases/25-repl-loop-subagent-history-cost-session/25-02-SUMMARY.md
  modified:
    - strands_code_cli/model/history.py
    - strands_code_cli/loop/btw.py
    - tests/model/test_model_switch.py
    - tests/loop/test_btw.py
decisions:
  - "Tracked `dropped_since_last` in `_append_or_merge_converted()` so `convert_history()` merges adjacent same-role turns caused by dropped empty messages without collapsing pre-existing adjacent user turns (`toolResult` + trailing `image` fixture)"
  - "Applied Advisory #1 in `_btw_target_id(raw_model, resolved_model)` by falling back to `model_id_of(resolved_model, '') or model_id_of(raw_model, '')` when `raw_model` is not a non-empty `str`"
requirements-completed:
  - HIST-01
status: complete
metrics:
  tasks: 2
  commits: 0
  plan_head_before: b9e1271a267ba5afb2b5b6dbf834419b7d5772ac
  completed: "2026-11-30T08:40:06Z"
---

# Phase 25 Plan 02: Nested `toolResult` Media, Reasoning Edges & `/btw` Fork Media Conversion Summary

**Closed `HIST-01` (`D-04`) across `model/history.py` and `loop/btw.py` in strict RED -> GREEN TDD order with shared media conversion helpers, full `canonical_prefix_hash()` switch-back invariance, and all static CI gates passing.**

## Tasks Executed

### Task 1 (`tracer`, TDD): Nested `toolResult` media conversion, `canonical_prefix_hash()` parity, reasoning edges & empty-message merge (`HIST-01`, `D-04`)
- **RED:** Updated `tests/model/test_model_switch.py:578` (`test_redacted_thinking_round_trips_and_drops_cleanly`) to assert `dropped == []` and added `TestHist01NestedToolResultAndReasoningEdges` (`test_nested_tool_result_media_converts_and_keeps_prefix_hash`, `test_reasoning_none_or_blank_signature_treated_as_unsigned`, `test_reasoning_text_none_drops_without_attribute_error`, `test_empty_converted_messages_dropped_and_adjacent_roles_merged`). Confirmed 9 failures before implementation.
- **GREEN:**
  - `strands_code_cli/model/history.py`: Added `_MEDIA_BLOCK_KEYS`, `_canonical_tool_result()` called from `_canonical_block()`, `_convert_tool_result_item()`, `_convert_tool_result_block()`, and shared `convert_media_block(block, *, media_ok=...)` delegated by `_convert_block()`.
  - Hardened `_convert_reasoning_block()` to treat `signature` as signed only when `isinstance(sig, str) and bool(sig.strip())` and coerce non-string `reasoningText.get("text")` (such as `None`) to `""` before `.strip()`.
  - Extracted `_append_or_merge_converted()` in `convert_history()` to omit empty converted messages and merge resulting adjacent same-role turns across dropped-message gaps.
  - Verified `tests/model/test_model_switch.py` (`186 passed`), `TestLoopUsageWiring` restricted-module hygiene (`6 passed`), and `xenon --max-absolute B` passed before expanding to Task 2.

### Task 2 (`auto`, TDD): Extend `fork_btw_history` and `build_btw_agent` for media-less side targets (`HIST-01`, `D-04`)
- **RED:** Added `TestBtwMediaConversion` (`test_fork_btw_history_allow_media_false_and_role_merge`, `test_build_btw_agent_converts_media_for_medialess_targets`) in `tests/loop/test_btw.py`. Confirmed 2 failures before implementation.
- **GREEN:**
  - `strands_code_cli/loop/btw.py`: Imported `convert_media_block` (`model/history.py`) and `supports_media` (`model/model_switch.py`), extracted `_convert_fork_summary()` and `_btw_target_id()` (with Advisory #1 fallback `model_id_of(resolved_model, "") or model_id_of(raw_model, "")`), threaded `allow_media: bool = True` through `_convert_fork_block()`, `_fork_message_content()`, and `fork_btw_history()` (merging adjacent same-role lists when intermediate messages drop), and resolved `allow_media = supports_media(target_id) if target_id else True` in `build_btw_agent()` after `create_harness(**kwargs)`.

## Deviations from Plan

### Gap-Only Adjacent Role Merge in `convert_history()`
- Initial unconditional adjacent same-role merge in `_append_or_merge_converted()` collapsed `_fixture_history()`'s pre-existing consecutive `user` messages (`toolResult` followed by a top-level `image` user message), breaking 10 existing `TestCanonicalPrefixHash` / `TestConvertHistory` / `TestRichHistory` / `TestPrepareResumedHistory` assertions.
- Updated `_append_or_merge_converted()` to track `dropped_since_last` so adjacent same-role turns merge specifically across dropped empty messages (`D-04`), leaving pre-existing message boundaries intact.

### Parallel Wave 1 Commit Deferral
- Per Wave 1 execution instructions, `git add` and `git commit` were skipped so the orchestrator creates atomic commits after Wave 1 completes (`commits: 0` against `b9e1271a267ba5afb2b5b6dbf834419b7d5772ac`).

## Verification Outputs

Executed after the final edit:
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/model/ tests/loop/test_btw.py tests/cost/test_cost_context.py -q` -> `381 passed, 1 deselected, 17 warnings in 16.47s`
- `uv run --group dev ruff check strands_code_cli/model strands_code_cli/loop tests/model tests/loop` -> `All checks passed!`
- `uv run --group dev ruff format --check strands_code_cli/model strands_code_cli/loop tests/model tests/loop` -> `33 files already formatted`
- `uv run --group dev xenon --max-absolute B strands_code_cli/model strands_code_cli/loop tests/model tests/loop` -> exited `0` (`CC <= 10`)
- `uv run --group dev lint-imports` -> `Analyzed 77 files, 306 dependencies. ... Contracts: 5 kept, 0 broken.`
- `uv lock --check` -> `Resolved 143 packages in 2ms`
- `git diff ee42ea2 -- strands_code_agent/` -> empty (`D-24` preserved)

## Self-Check: PASSED
- All 4 target source/test files modified cleanly (`strands_code_cli/model/history.py`, `strands_code_cli/loop/btw.py`, `tests/model/test_model_switch.py`, `tests/loop/test_btw.py`) and `25-02-SUMMARY.md` created on disk.
- No files from Plan `25-01` (`cost/*`, `session/*`) or `strands_code_agent/` were touched.
- All tests, `ruff`, `xenon`, `lint-imports`, `uv lock --check`, and restricted-module hygiene checks passed after final edit.
