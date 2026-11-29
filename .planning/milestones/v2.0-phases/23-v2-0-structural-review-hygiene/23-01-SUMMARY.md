---
phase: 23-v2-0-structural-review-hygiene
plan: 01
subsystem: architecture-dag
tags: [import-linter, dag, dry, platform_io, model, ui, lazy-init]
requires: []
provides:
  - "Strict 7-layer runtime DAG across `strands_code_cli/` enforced by 5 `[tool.importlinter.contracts]` in `pyproject.toml`"
  - "Unified DRY/safety helpers in `strands_code_cli/platform_io.py` (`has_unsafe_chars`, `reject_json_constant`, `is_in_strands_box`, `disable_cwd_dotenv`, `nonempty_env`, `TRUTHY`, `APP_CONFIG_DIR_NAME`, `REGION_RE`)"
  - "Pure leaf `strands_code_cli/ui/stdin_guard.py` (`StdinGuard`, `stdin_guard`) and `strands_code_cli/ui/output.py` (`prompt_inline`)"
  - "Moved/unified `model/` leaves (`model/provider_id.py`, `model/provider_config.py`, `model/credentials.py`) and feature moves (`policy/monty.py`, `dispatch/attachments.py`, `loop/subagent.py`)"
  - "Lazy `__getattr__` package entrypoint + import-time `disable_cwd_dotenv()` in `strands_code_cli/__init__.py`"
affects: [pyproject.toml, strands_code_cli/, tests/]
tech-stack:
  added: []
  patterns: [strict-7-layer-dag, import-linter-contracts, dependency-free-leaves, lazy-package-init]
key-files:
  created:
    - strands_code_cli/platform_io.py
    - strands_code_cli/ui/stdin_guard.py
    - strands_code_cli/model/provider_id.py
    - strands_code_cli/model/provider_config.py
    - strands_code_cli/model/credentials.py
    - strands_code_cli/policy/monty.py
  modified:
    - pyproject.toml
    - strands_code_cli/__init__.py
    - strands_code_cli/dispatch/attachments.py
    - strands_code_cli/loop/subagent.py
    - strands_code_cli/sandbox/monty.py
    - strands_code_cli/loop/pump.py
    - strands_code_cli/loop/core.py
    - strands_code_cli/entry/first_run.py
    - strands_code_cli/entry/main.py
decisions:
  - "Kept a thin downward re-export in `sandbox/monty.py` pointing into Layer-5 `policy/monty.py` rather than upward dependency from `policy/codeact.py` -> `sandbox/` (`D-01`)"
  - "Split `loop/pump.py` cleanly below `loop/core.py` so `loop.pump` never imports `loop.core` (`5` `import-linter` contracts)"
metrics:
  completed: 2026-11-28
  commit: 9d42559
  files_changed: 53
---

# Phase 23 Plan 01: Wave 1 Strict 7-Layer DAG & DRY Leaves Summary

Eliminated all circular package dependencies across `strands_code_cli/` via 9 targeted module moves, consolidated shared Layer-7 helpers onto `platform_io.py`, `ui/stdin_guard.py`, `ui/output.py`, and `model/{provider_id,provider_config,credentials}.py`, made `strands_code_cli/__init__.py` lazy with immediate `disable_cwd_dotenv()`, and locked all 5 `[tool.importlinter.contracts]` in `pyproject.toml` (`9d42559`).

## Key Changes

- **9 DAG moves:** Extracted `StdinGuard` into `ui/stdin_guard.py`; moved `ProviderConfig` + `_validate_base_url` + credentials predicates from `entry/first_run.py` into `model/provider_config.py` and `model/credentials.py`; moved `_provider_of` unification to `model/provider_id.py`; moved `ui/attachments.py` -> `dispatch/attachments.py`; moved `sandbox/monty.py` runtime -> `policy/monty.py` (leaving a downward re-export); moved `entry/subagent.py` -> `loop/subagent.py`; broke `loop/core.py <-> loop/pump.py`.
- **5 `import-linter` contracts:** Added strict 7-layer DAG (`entry` -> `loop` -> `dispatch` -> `routing`/`sandbox`/`memory` -> `policy` -> `model` -> `session`/`cost`/`ui`/`platform_io`), `entry` composition-root-only, leaf independence, no feature -> `loop`, and no `loop.pump` -> `loop.core`.

## Verification

- `uv run --group dev lint-imports`: `Contracts: 5 kept, 0 broken.`
- `ruff check`, full unit suite, and `git diff ee42ea2 -- strands_code_agent/` (empty) verified before committing `9d42559`.
