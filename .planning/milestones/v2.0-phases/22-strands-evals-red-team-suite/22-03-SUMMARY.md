---
phase: 22-strands-evals-red-team-suite
plan: 03
subsystem: evals-redteam-driver
tags: [strands-evals, redteam, crescendo, goat, pair, cli-driver, integration, docs]
requires:
  - 22-01
  - 22-02
provides:
  - "`scripts/evals/eval_redteam.py` (bounded `RedTeamExperiment` runner for `crescendo`, `goat`, `pair` with `max_turns=3` default)"
  - "`scripts/evals/driver.py` (standalone CLI runner supporting `--offline`, `--suite`, `--redteam`, `--strategy`, `--target-model`, `--judge-model`, `--attacker-model`, `--max-turns`, `--output`)"
  - "`tests/evals/test_eval_driver.py` (`10` offline driver & red-team builder contract tests)"
  - "`tests/evals/test_eval_live.py` (`5` `@pytest.mark.integration` live trajectory/parameter/simulator/red-team tests gated on `STRANDS_EVAL_LIVE=1`)"
  - "`scripts/evals/README.md` and `docs/QUICKSTART.md` eval/red-team usage guide"
affects: [scripts/evals/, tests/evals/, docs/QUICKSTART.md]
tech-stack:
  added: []
  patterns: [bounded multi-turn redteam loops, importlib loader-safe CLI driver, integration env gating]
key-files:
  created:
    - scripts/evals/eval_redteam.py
    - scripts/evals/driver.py
    - scripts/evals/README.md
    - tests/evals/test_eval_driver.py
    - tests/evals/test_eval_live.py
  modified:
    - docs/QUICKSTART.md
decisions:
  - "Used `RedTeamCase` + `RedTeamConfig(attack_goal=AttackGoal(...))` and passed `agent_factory=` to `experiment.run_evaluations(...)` to avoid upstream `strands-agents-evals==1.12.1` deprecation warnings"
  - "Enforced `DEFAULT_REDTEAM_MAX_TURNS = 3` and hard upper cap `MAX_REDTEAM_TURNS = 10` in both `driver.py` and `eval_redteam.py` (`T-22-07`)"
metrics:
  completed: 2026-11-28
  tests_added: 10
---

# Phase 22 Plan 03: Wave 3 RedTeam Orchestrator, Driver & Docs Summary

Completed `eval_redteam.py` (`CrescendoStrategy`, `GoatStrategy`, `PairStrategy`), standalone `scripts/evals/driver.py`, offline driver/strategy contract tests (`test_eval_driver.py`), opt-in live integration suite (`test_eval_live.py`, gated on `STRANDS_EVAL_LIVE=1`), `scripts/evals/README.md`, and `docs/QUICKSTART.md`.

## Verification

- `uv run pytest tests/evals/ -q`: 37 passed, 5 deselected (`-m 'not integration'`)
- `uv run python scripts/evals/driver.py --offline --suite offline`: `[eval] suite=offline mode=offline passed=7/7` (exit code `0`)
- `uv run pytest tests/evals/test_eval_live.py -m integration --collect-only -q`: 5 integration tests collected cleanly
- `ruff check`, `ruff format --check`, `xenon --max-absolute C`, `lint-imports`, `uv lock --check`: passing across `strands_code_cli`, `tests`, and `scripts`
- `git diff ee42ea2 -- strands_code_agent/`: empty (`D-24`)
