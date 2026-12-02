---
phase: 25-repl-loop-subagent-history-cost-session
plan: "01"
subsystem: cost-session
tags: [cost, compaction, live-pricing, session-index, flock, horizontal-backport]
requires: []
provides:
  - "Binary-safe `_tool_result_chars()` + `_tool_result_item_chars()` in `strands_code_cli/cost/cost_context.py` (`COST-03`/`D-03`)"
  - "Bedrock-safe `compact_messages()` user-start summary merge and top-folded re-grounding via `_has_user_text()` / `_ensure_trailing_user_text()` in `strands_code_cli/cost/cost_context.py` (`COST-03`/`D-03`)"
  - "Shared fail-soft `_parse_fetched_at()`, `_is_fresh_cache()`, `is_stale_payload()`, `valid_nonneg_price()`, `_valid_pos_window()`, and `_slot_pair()` in `strands_code_cli/cost/live_pricing.py` horizontally applied across Bedrock, OpenRouter, LiteLLM, Anthropic cache, and `/cost table` (`COST-03`/`D-03`)"
  - "Concurrency-safe `SessionIndex` (`_index_lock()`, `_read_entries_from_disk()`, `_mutate_entry()`) with `fcntl.flock(LOCK_EX)` reload-and-merge writes on sibling `index.lock` (`0o600`, `refuse_symlink`, `O_NOFOLLOW`, non-POSIX fallback) and `_updated_at_sort_key()` in `strands_code_cli/session/session_index.py` (`SESS-02`/`D-05`)"
affects:
  - strands_code_cli/cost/cost_context.py
  - strands_code_cli/cost/live_pricing.py
  - strands_code_cli/session/session_index.py
  - tests/cost/test_cost_context.py
  - tests/cost/test_live_pricing.py
  - tests/session/test_session_index.py
tech-stack:
  added: []
  patterns:
    - "Structural `toolResult['content']` char counting excludes raw binary `bytes` inside `image`/`video`/`document` blocks while preserving `text` and `json` accounting"
    - "Compaction merges `SUMMARY_MARKER` into `recent[0]['content']` when `recent[0]['role'] == 'user'` and folds trimmed `last_user_text` into the top summary block so Bedrock Converse turn alternation never breaks"
    - "All pricing cache readers and row formatters share `_parse_fetched_at()`, `_is_fresh_cache()`, `is_stale_payload()`, `valid_nonneg_price()`, `_valid_pos_window()`, and `_slot_pair()` (rejecting `bool`, `NaN`, `Inf`, and `< 0` while preserving valid `window` on partial entries)"
    - "All 6 `SessionIndex` mutators serialize via `_mutate_entry()` under `fcntl.flock(LOCK_EX)` on `index.lock`, reloading `index.json` inside the lock before single-entry merge and `atomic_write_text(..., mode=0o600)`"
key-files:
  created:
    - .planning/phases/25-repl-loop-subagent-history-cost-session/25-01-SUMMARY.md
  modified:
    - strands_code_cli/cost/cost_context.py
    - strands_code_cli/cost/live_pricing.py
    - strands_code_cli/session/session_index.py
    - tests/cost/test_cost_context.py
    - tests/cost/test_live_pricing.py
    - tests/session/test_session_index.py
decisions:
  - "Extracted `_tool_result_item_chars()` and `_valid_pos_window()` / `_bedrock_table_rows()` / `_openrouter_table_rows()` so every modified/new function stays at `CC <= 8` (`xenon --max-absolute B`)"
  - "Applied Advisory #3 from `25-PLAN-CHECK.md` by explicitly rejecting `bool` in `_parse_litellm_entry` rate fields and `_valid_pos_window()` alongside `valid_nonneg_price()` and `_parse_fetched_at()`"
  - "Sanitized cached OpenRouter entries inside `openrouter_entry()` and `_append_openrouter_table_section()` via `_slot_pair()` and `_valid_pos_window()` so pre-existing poisoned disk caches also fail safe"
requirements-completed:
  - COST-03
  - SESS-02
status: complete
metrics:
  tasks: 3
  commits: 0
  plan_head_before: b9e1271a267ba5afb2b5b6dbf834419b7d5772ac
  completed: "2026-11-30T08:39:35Z"
---

# Phase 25 Plan 01: Binary-Safe Cost/Compaction, Fail-Soft Live Pricing & Locked `SessionIndex` Summary

**Closed `COST-03` and `SESS-02` across `cost/cost_context.py`, `cost/live_pricing.py`, and `session/session_index.py` in strict RED -> GREEN TDD order with shared DRY helpers, Advisory #3 `bool` rejection, and full static gate compliance.**

## Tasks Executed

### Task 1 (`tracer`, TDD): Binary-safe `_tool_result_chars` & Bedrock-safe `compact_messages` (`COST-03`, `D-03`)
- **RED:** Added `test_estimate_messages_tokens_ignores_binary_bytes_in_tool_result`, `test_compact_messages_merges_summary_when_recent_starts_with_user`, and `test_compact_messages_folds_trimmed_last_user_into_top_summary` in `tests/cost/test_cost_context.py`. Confirmed 3 failures (45,046 tokens vs `0` on binary `toolResult` bytes, consecutive `["user", "user", ...]` roles, and dangling trailing `"user"` turn).
- **GREEN:**
  - `strands_code_cli/cost/cost_context.py`: Extracted `_tool_result_item_chars()` and `_tool_result_chars()` and wired `_block_chars()` to count `text` and `json` payloads while assigning `0` chars to raw binary `bytes` inside `image`/`video`/`document` blocks.
  - `strands_code_cli/cost/cost_context.py`: Extracted `_has_user_text()`, updated `_ensure_trailing_user_text()` to fold trimmed `last_user_text` into the top summary block, and updated `compact_messages()` to prepend `SUMMARY_MARKER` into a copied `recent[0]["content"]` whenever `recent[0]["role"] == "user"`.
  - Verified tracer end-to-end (`97 passed` in `tests/cost/test_cost_context.py`, `xenon` green) before expanding to Task 2.

### Task 2 (`auto`, TDD): Fail-soft `fetched_at` and non-negative finite price guards (`COST-03`, `D-03`)
- **RED:** Added `TestCost03FailSoftPricingAndSentinels` (`test_corrupt_fetched_at_fails_soft_across_caches`, `test_openrouter_negative_and_non_finite_prices_preserve_window_only`, `test_litellm_and_bedrock_reject_negative_nonfinite_and_bool_prices`) in `tests/cost/test_live_pricing.py` and `test_price_table_handles_corrupt_fetched_at_and_negative_slots` in `tests/cost/test_cost_context.py`. Confirmed 8 failures (`ValueError`/`TypeError` on corrupt `fetched_at`, `-1000000.0` OpenRouter/LiteLLM sentinel pricing, and `ValueError` in `/cost table`).
- **GREEN:**
  - `strands_code_cli/cost/live_pricing.py`: Added `_parse_fetched_at()`, `_is_fresh_cache()`, `is_stale_payload()`, `valid_nonneg_price()`, `_valid_pos_window()`, `_slot_pair()`, and `_parse_openrouter_entry()`. Reused across `_bedrock_cache`, `_openrouter_cache`, `anthropic_models_cache`, `bedrock_live_price`, `_first_valid_dimension_price`, `_models_entries`, `openrouter_entry`, and `_parse_litellm_entry` (with Advisory #3 explicit `bool` rejection on rates and `max_input_tokens`).
  - `strands_code_cli/cost/cost_context.py`: Updated `_fetched_day()` to use `_parse_fetched_at()` + overflow guard, extracted `_bedrock_table_rows()` and `_openrouter_table_rows()` using `_slot_pair()`, and updated `_append_bedrock_table_section()` to use `live_pricing.is_stale_payload(bedrock)` (removing unused `import time`).

### Task 3 (`auto`, TDD): Concurrency-safe `SessionIndex` & safe `list_recent()` sorting (`SESS-02`, `D-05`)
- **RED:** Added `TestSess02ConcurrencyAndSortResilience` (`test_interleaved_instances_preserve_all_mutations`, `test_threaded_concurrent_mutations_lose_zero_entries`, `test_lock_file_mode_symlink_refusal_and_non_posix_fallback`, `test_list_recent_tolerates_non_string_updated_at`) in `tests/session/test_session_index.py`. Confirmed 4 failures (stale-cache overwrite clobbering sibling instances/threads, missing `index.lock`, and `TypeError` on non-string `updated_at`).
- **GREEN:**
  - `strands_code_cli/session/session_index.py`: Added `_LOCK_NAME = "index.lock"`, optional `fcntl` import with non-POSIX fallback, `_updated_at_sort_key()`, `_index_lock()` (`refuse_symlink(..., max_ancestors=2)`, `O_CREAT | O_RDWR | O_NOFOLLOW`, `0o600`, `fcntl.flock(LOCK_EX)` / `LOCK_UN`), `_read_entries_from_disk()`, and `_mutate_entry()`.
  - Routed all 6 mutators (`mint`, `ensure`, `forget`, `rename`, `set_model`, `update_title`) through `_mutate_entry()` with reload-and-merge atomic writes, refreshed `_ensure_loaded()` from disk on reads, and updated `list_recent()` to sort via `_updated_at_sort_key`.

## Deviations from Plan

### Orchestrator Commit Delegation
- Per Wave 1 execution constraints, `git add` and `git commit` were intentionally omitted so the parent orchestrator performs atomic commits after Wave 1 finishes.

### Advisory #3 & Complexity Decomposition (within plan scope)
- Applied Advisory #3 from `25-PLAN-CHECK.md` (`not isinstance(val, bool)` in `_parse_litellm_entry` rate fields and `_valid_pos_window()`).
- Extracted `_tool_result_item_chars`, `_valid_pos_window`, `_bedrock_table_rows`, and `_openrouter_table_rows` to keep all modified/new functions at `CC <= 8` (`xenon --max-absolute B`).

## Verification Outputs

Executed after the final edit:
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/cost/ tests/session/ -q` -> `227 passed, 1 deselected, 6 warnings in 9.58s`
- `uv run --group dev ruff check strands_code_cli/cost strands_code_cli/session tests/cost tests/session` -> `All checks passed!`
- `uv run --group dev ruff format --check strands_code_cli/cost strands_code_cli/session tests/cost tests/session` -> `13 files already formatted`
- `uv run --group dev xenon --max-absolute B strands_code_cli/cost strands_code_cli/session tests/cost tests/session` -> exited `0` (`CC <= 10`)
- `uv run --group dev lint-imports` -> `Analyzed 77 files, 306 dependencies. ... Contracts: 5 kept, 0 broken.`
- `uv lock --check` -> `Resolved 143 packages in 3ms` (exit `0`)
- `git diff ee42ea2 -- strands_code_agent/` -> empty (`D-24` preserved)
- Restricted-module hygiene (`test_no_budgets_or_enforcement_vocabulary`, `test_no_credential_persistence_sinks` in `tests/cost/test_cost_context.py`) -> passed.

## Self-Check: PASSED
- All 6 target files modified cleanly; `25-01-SUMMARY.md` created on disk.
- All cost/session tests, restricted-module hygiene tests, `ruff`, `xenon`, `lint-imports`, `uv lock --check`, and `D-24` checks passed after final edit.
