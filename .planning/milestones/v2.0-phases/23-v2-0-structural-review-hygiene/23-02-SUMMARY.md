---
phase: 23-v2-0-structural-review-hygiene
plan: 02
subsystem: model-memory-lower-layers
tags: [split, complexity, xenon, dry, model, memory, policy, cost]
requires: [23-01]
provides:
  - "Hard-split `model/model_switch.py` into `model/history.py`, `model/discovery.py`, `model/resolve.py`, and slim `model/model_switch.py`"
  - "Hard-split `memory/marketplace.py` into `memory/_github.py`, `memory/_archive.py`, `memory/_catalog.py`, `memory/_lock.py`, and slim `memory/marketplace.py`"
  - "Retired `_LEGACY_TRACE_LABELS` (`model_switch.py`) and dead `agent.model.generate` probe (`cost_context.py`), plus redundant `_atomic_write_text`/`_refuse_symlink` wrappers (`marketplace.py`)"
  - "Consolidated unsafe-char validation onto `platform_io.has_unsafe_chars` across `model/`, `memory/`, `policy/`, and `ui/`"
  - "`CC <= 10` (`rank A`/`B`) across all Layer-5/6/7 modules (`model/`, `memory/`, `policy/`, `cost/`, `ui/`, `session/`, `platform_io.py`)"
affects: [strands_code_cli/model/, strands_code_cli/memory/, strands_code_cli/policy/, strands_code_cli/cost/, strands_code_cli/ui/, tests/, scripts/evals/]
tech-stack:
  added: []
  patterns: [zero-facade-hard-split, cc-le-10, platform-io-dry]
key-files:
  created:
    - strands_code_cli/model/history.py
    - strands_code_cli/model/discovery.py
    - strands_code_cli/model/resolve.py
    - strands_code_cli/memory/_github.py
    - strands_code_cli/memory/_archive.py
    - strands_code_cli/memory/_catalog.py
    - strands_code_cli/memory/_lock.py
  modified:
    - strands_code_cli/model/model_switch.py
    - strands_code_cli/model/model_capabilities.py
    - strands_code_cli/model/provider_config.py
    - strands_code_cli/memory/marketplace.py
    - strands_code_cli/memory/memory_file.py
    - strands_code_cli/memory/memory_modes.py
    - strands_code_cli/cost/cost_context.py
    - strands_code_cli/cost/live_pricing.py
    - strands_code_cli/policy/core.py
    - strands_code_cli/policy/codeact.py
    - strands_code_cli/policy/policy_gate.py
    - strands_code_cli/policy/scope.py
    - strands_code_cli/policy/diff_gate.py
    - strands_code_cli/policy/monty.py
    - strands_code_cli/ui/completer.py
decisions:
  - "Hard-migrated all callers/tests across `strands_code_cli/`, `tests/`, and `scripts/` to canonical `model.*` and `memory._*` submodules with zero re-export facades (`D-02`)"
metrics:
  completed: 2026-11-28
  commit: e2338c4
  files_changed: 41
---

# Phase 23 Plan 02: Wave 2 Lower-Layer Splits & `CC <= 10` Summary

Hard-split `model/model_switch.py` (`history.py`, `discovery.py`, `resolve.py`) and `memory/marketplace.py` (`_github.py`, `_archive.py`, `_catalog.py`, `_lock.py`) with zero re-export facades, retired `_LEGACY_TRACE_LABELS` and `agent.model.generate`, unified unsafe-char checks onto `platform_io.has_unsafe_chars`, and refactored all Layers 5–7 modules (`model/`, `memory/`, `policy/`, `cost/`, `ui/`, `session/`, `platform_io.py`) to `CC <= 10` (`e2338c4`).

## Verification

- `xenon --max-absolute B` across `model/`, `memory/`, `policy/`, `cost/`, `ui/`, `session/`, `platform_io.py`, `lint-imports` (`5 kept, 0 broken`), `ruff`, full pytest suite, and empty `git diff ee42ea2 -- strands_code_agent/` verified before committing `e2338c4`.
