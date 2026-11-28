---
phase: 23-v2-0-structural-review-hygiene
plan: 03
subsystem: routing-sandbox
tags: [split, complexity, xenon, routing, sandbox, box, dry]
requires: [23-02]
provides:
  - "Hard-split `routing/core.py` into `routing/strategy.py`, `routing/validate.py`, `routing/questions.py`, and slim `routing/core.py`"
  - "Hard-split `sandbox/box.py` into `sandbox/providers.py`, `sandbox/render.py`, `sandbox/doctor.py`, `sandbox/cli.py`, and slim `sandbox/box.py`"
  - "Retired dead `routing/core.py:62-73` transport aliases (`D-05`), redundant `sandbox/box.py` `_atomic_write_text`/`_refuse_symlink` wrappers (`D-09`), and duplicated env/unsafe-char helpers"
  - "`CC <= 10` (`rank A`/`B`) across all `routing/` and `sandbox/` modules"
affects: [strands_code_cli/routing/, strands_code_cli/sandbox/, strands_code_cli/dispatch/core.py, strands_code_cli/entry/main.py, strands_code_cli/loop/core.py, tests/, scripts/]
tech-stack:
  added: []
  patterns: [zero-facade-hard-split, cc-le-10, platform-io-dry]
key-files:
  created:
    - strands_code_cli/routing/strategy.py
    - strands_code_cli/routing/validate.py
    - strands_code_cli/routing/questions.py
    - strands_code_cli/sandbox/providers.py
    - strands_code_cli/sandbox/render.py
    - strands_code_cli/sandbox/doctor.py
    - strands_code_cli/sandbox/cli.py
  modified:
    - strands_code_cli/routing/core.py
    - strands_code_cli/routing/transports.py
    - strands_code_cli/sandbox/box.py
    - strands_code_cli/dispatch/core.py
    - strands_code_cli/entry/main.py
    - strands_code_cli/loop/core.py
decisions:
  - "Migrated `entry/main.py` (`box_app`) to import cleanly from `strands_code_cli/sandbox/cli.py` and hard-migrated all routing/sandbox test imports (`D-02`)"
metrics:
  completed: 2026-11-28
  commit: 9c12993
  files_changed: 26
---

# Phase 23 Plan 03: Wave 3 Routing & Sandbox Splits & `CC <= 10` Summary

Hard-split `routing/core.py` (`strategy.py`, `validate.py`, `questions.py`) and `sandbox/box.py` (`providers.py`, `render.py`, `doctor.py`, `cli.py`) with zero re-export facades, retired dead `routing/core.py` transport aliases and duplicate persistence/env wrappers, and refactored all `routing/` and `sandbox/` functions (`_render_agent_env`, `_candidate_skip_reason`, etc.) to `CC <= 10` (`9c12993`).

## Verification

- `xenon --max-absolute B strands_code_cli/routing strands_code_cli/sandbox`, `lint-imports` (`5 kept, 0 broken`), full pytest suite, and empty `git diff ee42ea2 -- strands_code_agent/` verified before committing `9c12993`.
