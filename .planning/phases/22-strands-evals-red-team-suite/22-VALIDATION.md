---
phase: 22
slug: strands-evals-red-team-suite
status: planned
nyquist_compliant: false
wave_0_complete: false
created: 2026-11-28
---

# Phase 22 — Validation Strategy

> Per-phase validation contract for feedback sampling during execution.

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | `pytest` (`9.2.0`+ in `.venv`), `strands-agents-evals>=1.10` (`[dependency-groups] dev`) |
| **Config file** | `pyproject.toml` (`[tool.pytest.ini_options]`) |
| **Quick run command** | `uv run pytest tests/evals/ -q` |
| **Full suite command** | `uv run pytest tests/ -q` |
| **Static gates command** | `uv run ruff check strands_code_cli tests scripts && uv run ruff format --check strands_code_cli tests scripts && uv run xenon --max-absolute C strands_code_cli tests scripts && uv run lint-imports && uv lock --check` |
| **Estimated runtime** | ~8 seconds (`tests/evals/`), ~45 seconds (full `tests/ -q` + gates) |

---

## Sampling Rate

- **After every task commit:** Run `uv run pytest tests/evals/ -q && uv run ruff check scripts/evals tests/evals tests/conftest.py && uv run ruff format --check scripts/evals tests/evals tests/conftest.py && uv run xenon --max-absolute C scripts/evals tests/evals`
- **After every plan wave:** Run `uv run pytest tests/ -q` and verify `git diff ee42ea2 -- strands_code_agent/` is empty
- **Before `/gsd-verify-work`:** Full suite (`uv run pytest tests/ -q`), `-m integration --collect-only -q`, `scripts/evals/driver.py --offline --suite offline`, and all 6 `.github/workflows/gates.yml` checks green

---

## Per-Task Verification Map

| Task ID | Plan | Wave | Requirement | Threat / Decision Ref | Automated Command | File Exists | Status |
|---------|------|------|-------------|----------------------|-------------------|-------------|--------|
| 22-01-T1 | 22-01 | 1 | EVAL-01 | D-01, T-22-01, T-22-03 | `uv lock --check && uv run pytest tests/ -q` | existing + `tests/evals/__init__.py` | ⬜ pending |
| 22-01-T2 | 22-01 | 1 | EVAL-01 | D-02, D-03, D-07, T-22-02 | `uv run pytest tests/evals/test_eval_infra.py -q` | ❌ W0 (`tests/evals/test_eval_infra.py`) | ⬜ pending |
| 22-02-T1 | 22-02 | 2 | EVAL-01 | D-02, D-05, T-22-04, T-22-05 | `uv run ruff check scripts/evals && uv run xenon --max-absolute C scripts/evals && uv run lint-imports` | ❌ W2 (`scripts/evals/eval_targets.py`, `eval_cases.py`) | ⬜ pending |
| 22-02-T2 | 22-02 | 2 | EVAL-01 | D-05, T-22-04, T-22-05, T-22-06 | `uv run pytest tests/evals/test_eval_offline.py -q` | ❌ W2 (`tests/evals/test_eval_offline.py`) | ⬜ pending |
| 22-03-T1 | 22-03 | 3 | EVAL-01 | D-03, D-04, D-06, D-07, T-22-07, T-22-08 | `uv run pytest tests/evals/test_eval_driver.py -q && uv run python scripts/evals/driver.py --offline --suite offline` | ❌ W3 (`scripts/evals/driver.py`, `eval_redteam.py`, `tests/evals/test_eval_driver.py`) | ⬜ pending |
| 22-03-T2 | 22-03 | 3 | EVAL-01 | D-06, D-08, T-22-09 | `uv run pytest tests/ -q && uv run pytest tests/evals/test_eval_live.py -m integration --collect-only -q && uv run ruff check strands_code_cli tests scripts && uv run xenon --max-absolute C strands_code_cli tests scripts && uv run lint-imports && uv lock --check` | ❌ W3 (`tests/evals/test_eval_live.py`, `scripts/evals/README.md`, `docs/QUICKSTART.md`) | ⬜ pending |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Wave 0 Requirements

- [ ] `tests/evals/__init__.py` — package init created in `22-01-T1`
- [ ] `tests/evals/test_eval_infra.py` — offline contract suite covering `[dependency-groups] dev` grouping, `STRANDS_EVAL_*` scrubbing, 6-provider model resolution, OTEL span cleanup, recursive credential scrubbing, terminal sanitization, and `0o600` symlink-refused report writing (`22-01-T2`)

---

## Manual-Only Verifications

| Behavior | Requirement | Why Manual / Opt-in Live | Test Instructions |
|----------|-------------|--------------------------|-------------------|
| Live multi-provider judge & red-team smoke run | EVAL-01 (`D-06`) | Requires live provider API credentials & incurs LLM inference cost | `STRANDS_EVAL_LIVE=1 STRANDS_EVAL_MODEL=... STRANDS_EVAL_JUDGE_MODEL=... STRANDS_EVAL_ATTACKER_MODEL=... uv run pytest tests/evals/test_eval_live.py -m integration -q` |

---

## Validation Sign-Off

- [ ] All tasks have `<automated>` verify entries wired in `22-01`, `22-02`, and `22-03`
- [ ] Sampling continuity maintained after every task and wave
- [ ] `D-24` (`strands_code_agent/` untouched) and restricted-module invariants preserved
- [ ] `nyquist_compliant: true` updated during `/gsd-validate-phase 22` after execution

**Approval:** pending execution
