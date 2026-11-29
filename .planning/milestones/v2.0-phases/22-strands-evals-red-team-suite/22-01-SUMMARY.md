---
phase: 22-strands-evals-red-team-suite
plan: 01
subsystem: evals-infra
tags: [strands-evals, opentelemetry, multi-provider, reporting, conftest]
requires: []
provides:
  - "`strands-agents-evals>=1.10` (`1.12.1` locked) strictly in `[dependency-groups] dev`"
  - "`STRANDS_EVAL_*` hermetic test isolation in `tests/conftest.py`"
  - "`scripts/evals/eval_models.py` (6-provider resolver with `web_search=False, caching=False`)"
  - "`scripts/evals/eval_telemetry.py` (`EvalTelemetrySession` + `StrandsInMemorySessionMapper`)"
  - "`scripts/evals/eval_reporting.py` (`scrub_eval_payload`, `format_stdout_summary`, `write_eval_report` at `0o600`)"
  - "`tests/evals/test_eval_infra.py` (`17/17` offline tests passing)"
affects: [pyproject.toml, uv.lock, tests/conftest.py, scripts/evals/, tests/evals/]
tech-stack:
  added: [strands-agents-evals==1.12.1]
  patterns: [dev-only optional evals, OTel span clearing, recursive secret scrubbing, atomic_write_text 0o600]
key-files:
  created:
    - scripts/evals/eval_models.py
    - scripts/evals/eval_telemetry.py
    - scripts/evals/eval_reporting.py
    - tests/evals/__init__.py
    - tests/evals/test_eval_infra.py
  modified:
    - pyproject.toml
    - uv.lock
    - tests/conftest.py
decisions:
  - "Confirmed `StrandsEvalsTelemetry.in_memory_exporter` property and custom `SDKTracerProvider` isolated mode to prevent global OTel TracerProvider override warnings across tests"
  - "Placed `sanitize_display` + `sanitize_multiline` (`strands_code_cli.ui.console`) and recursive `scrub_credentials` (`strands_code_cli.cost.cost_context`) in `eval_reporting.py` alongside `atomic_write_text(..., mode=0o600, refuse_ancestors=2)`"
metrics:
  completed: 2026-11-28
  tests_added: 17
---

# Phase 22 Plan 01: Wave 1 Eval Foundation Summary

Locked `strands-agents-evals==1.12.1` strictly in `[dependency-groups] dev`, extended `tests/conftest.py` `_PROVIDER_ENV_VARS` with `STRANDS_EVAL_*`, verified live `strands_evals` API signatures, and shipped `eval_models.py`, `eval_telemetry.py`, `eval_reporting.py`, and `tests/evals/test_eval_infra.py`.

## Verification

- `uv run pytest tests/evals/test_eval_infra.py -q`: 17 passed (`0` skipped, zero AWS credentials)
- `ruff check`, `ruff format --check`, `xenon --max-absolute C`, `lint-imports`, `uv lock --check`: passing
- `git diff ee42ea2 -- strands_code_agent/`: empty (`D-24`)
