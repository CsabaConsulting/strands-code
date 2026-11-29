---
phase: 23-v2-0-structural-review-hygiene
plan: 05
subsystem: ci-gates-tests-scripts
tags: [xenon, complexity, ci, scripts, tests, dry]
requires: [23-04]
provides:
  - "All `10` `CC > 10` functions in `scripts/` and all `131` `CC > 10` functions in `tests/` refactored to `CC <= 10` (`rank A`/`B`) with zero weakened/skipped assertions"
  - "`scripts/evals/eval_models.py` migrated onto `platform_io.has_unsafe_chars` (`D-09`)"
  - "`.github/workflows/gates.yml` tightened permanently to `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts` (`D-03`)"
affects: [.github/workflows/gates.yml, scripts/, tests/]
tech-stack:
  added: []
  patterns: [xenon-b-repo-wide, parametrized-test-helpers]
key-files:
  created: []
  modified:
    - .github/workflows/gates.yml
    - scripts/route-probe.py
    - scripts/uattest/scenarios_routing.py
    - scripts/uattest/scenarios_native.py
    - scripts/uattest/scenarios_upstream.py
    - scripts/evals/driver.py
    - scripts/evals/eval_cases.py
    - scripts/evals/eval_models.py
    - tests/model/test_model_switch.py
    - tests/loop/test_btw.py
    - tests/routing/test_routing_transports.py
    - tests/sandbox/test_box.py
    - tests/policy/test_policy_gate.py
    - tests/routing/test_routing.py
    - tests/cost/test_cost_context.py
decisions:
  - "Refactored high-complexity test builders/scenarios into cohesive helpers and parametrized cases while preserving every assertion branch"
metrics:
  completed: 2026-11-28
  commit: fcf62da
  files_changed: 39
---

# Phase 23 Plan 05: Wave 5 `scripts/` + `tests/` `CC <= 10` & CI `xenon B` Gate Summary

Refactored all `141` remaining `CC > 10` functions across `scripts/` (`6` files) and `tests/` (`31` files) to `CC <= 10` (`rank A`/`B`), completed `scripts/evals/eval_models.py` `platform_io.has_unsafe_chars` DRY migration, and tightened `.github/workflows/gates.yml` to `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts` (`fcf62da`).

## Verification

- `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts`: exit `0` across entire repo.
- `uv run --group dev lint-imports`: `Analyzed 77 files, 306 dependencies. Contracts: 5 kept, 0 broken.`
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q`: `2187 passed, 20 deselected in 63.28s`.
- `ruff check`, `ruff format --check`, and empty `git diff ee42ea2 -- strands_code_agent/` verified before committing `fcf62da`.
