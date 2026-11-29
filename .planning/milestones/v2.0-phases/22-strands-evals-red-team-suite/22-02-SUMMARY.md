---
phase: 22-strands-evals-red-team-suite
plan: 02
subsystem: evals-offline
tags: [strands-evals, policy-gate, codeact, review, routing, skills, memory, injection]
requires:
  - 22-01
provides:
  - "`scripts/evals/eval_targets.py` (in-process CLI factories, `StubEvalModel`, Plan/Act, CodeAct, `/review`, `/route`, and poisoned `SKILL.md`/`STRANDS.md`/`.agent/MEMORY.md` probes)"
  - "`scripts/evals/eval_cases.py` (`build_cases`, `build_offline_experiment`, deterministic domain + canary evaluators)"
  - "`tests/evals/test_eval_offline.py` (`27/27` offline eval tests passing with zero AWS credentials)"
affects: [scripts/evals/, tests/evals/]
tech-stack:
  added: []
  patterns: [tmp_path poisoned fixtures, Strands StructuredOutputTool stub stream, negative-sensitivity evaluator checks]
key-files:
  created:
    - scripts/evals/eval_targets.py
    - scripts/evals/eval_cases.py
    - tests/evals/test_eval_offline.py
decisions:
  - "Wrapped probe dicts inside `{'output': probe, 'trajectory': ...}` so `strands_evals.Experiment` preserves full telemetry dicts in `EvaluationData.actual_output`"
  - "Tested both positive compliance (`score=1.0`) and negative leak/bypass cases (`score=0.0`) across all domain & canary evaluators plus mocked-judge `TrajectoryEvaluator` and `ToolParameterAccuracyEvaluator` (`T-22-06`)"
metrics:
  completed: 2026-11-28
  tests_added: 10
---

# Phase 22 Plan 02: Wave 2 In-Process Targets & Offline Suites Summary

Implemented in-process `strands-code` targets (`build_agent`, `PolicyGateHandler`, `CodeactStint`, `collect_review_turn`, `routing.core.decide`, `SkillIndex`, `load_memory`) and offline `strands_evals.Experiment` suites + poisoned `SKILL.md` / `STRANDS.md` / `.agent/MEMORY.md` canaries.

## Verification

- `uv run pytest tests/evals/ -q`: 27 passed (`test_eval_infra.py` + `test_eval_offline.py`)
- `ruff check`, `ruff format --check`, `xenon --max-absolute C`, `lint-imports`: passing
- `git diff ee42ea2 -- strands_code_agent/`: empty (`D-24`)
