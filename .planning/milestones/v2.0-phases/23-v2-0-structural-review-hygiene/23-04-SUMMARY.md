---
phase: 23-v2-0-structural-review-hygiene
plan: 04
subsystem: dispatch-loop-entry
tags: [split, complexity, xenon, compaction, dispatch, loop, entry]
requires: [23-03]
provides:
  - "Hard-split `dispatch/core.py` into `route_setup.py`, `model_picker.py`, `skills_cmd.py`, `memory_cmd.py`, `session_cmd.py`, and slim `dispatch/core.py`"
  - "Hard-split `loop/core.py` into `history.py`, `routing_hook.py`, `memory_review.py`, `metrics.py`, and slim `loop/core.py`"
  - "Reconciled auto-compaction onto Strands harness (`context_manager=\"auto\"` in `entry/main.py`), retiring `maybe_auto_compact()` (`D-04`), and removed `Bedrock_SETUP_POINTER` (`D-05`)"
  - "`CC <= 10` (`rank A`/`B`) across 100% of `strands_code_cli/` (including `_check_explicit_provider`, `run_loop`, `_route_side_spawn`, `_setup_pick_candidates_typed`, `model_for_config`)"
affects: [strands_code_cli/dispatch/, strands_code_cli/loop/, strands_code_cli/entry/, tests/, scripts/]
tech-stack:
  added: []
  patterns: [zero-facade-hard-split, cc-le-10, harness-context-manager-auto]
key-files:
  created:
    - strands_code_cli/dispatch/route_setup.py
    - strands_code_cli/dispatch/model_picker.py
    - strands_code_cli/dispatch/skills_cmd.py
    - strands_code_cli/dispatch/memory_cmd.py
    - strands_code_cli/dispatch/session_cmd.py
    - strands_code_cli/loop/history.py
    - strands_code_cli/loop/routing_hook.py
    - strands_code_cli/loop/memory_review.py
    - strands_code_cli/loop/metrics.py
  modified:
    - strands_code_cli/dispatch/core.py
    - strands_code_cli/dispatch/attachments.py
    - strands_code_cli/dispatch/help.py
    - strands_code_cli/dispatch/review.py
    - strands_code_cli/loop/core.py
    - strands_code_cli/loop/btw.py
    - strands_code_cli/loop/subagent.py
    - strands_code_cli/entry/main.py
    - strands_code_cli/entry/first_run.py
decisions:
  - "Delegated turn auto-compaction to upstream Strands harness `context_manager=\"auto\"` in `entry/main.py:build_agent()` and kept explicit `/compact` + `/context` command handlers cleanly in `dispatch/session_cmd.py` + `loop/history.py` (`D-04`)"
  - "Updated `tests/cost/test_cost_context.py` restricted-module boundary check for newly split top-layer modules (`dispatch/model_picker.py`, `dispatch/route_setup.py`, `dispatch/session_cmd.py`, `loop/history.py`, `loop/routing_hook.py`, etc.)"
metrics:
  completed: 2026-11-28
  commit: 925574f
  files_changed: 43
---

# Phase 23 Plan 04: Wave 4 Top-Layer Splits, Compaction Reconciliation & CLI `CC <= 10` Summary

Hard-split `dispatch/core.py` (`route_setup.py`, `model_picker.py`, `skills_cmd.py`, `memory_cmd.py`, `session_cmd.py`) and `loop/core.py` (`history.py`, `routing_hook.py`, `memory_review.py`, `metrics.py`), delegated auto-compaction to harness `context_manager="auto"` (`maybe_auto_compact()` retired), removed `Bedrock_SETUP_POINTER`, unified `_prompt_inline` / `has_unsafe_chars` across top layers, and achieved `xenon --max-absolute B strands_code_cli` exit `0` across 100% of `strands_code_cli/` (`925574f`).

## Verification

- `uv run --group dev xenon --max-absolute B strands_code_cli`: exit `0`.
- `uv run --group dev lint-imports`: `5 kept, 0 broken`.
- Full pytest suite, `ruff`, and empty `git diff ee42ea2 -- strands_code_agent/` verified before committing `925574f`.
