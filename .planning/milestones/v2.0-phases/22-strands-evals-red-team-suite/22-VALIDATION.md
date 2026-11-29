---
phase: 22
slug: strands-evals-red-team-suite
status: validated
nyquist_compliant: true
wave_0_complete: true
created: 2026-11-28
validated: 2026-11-28
---

# Phase 22 — Validation Strategy

> Per-phase validation contract verified on `4799dc7` with zero runtime modifications.

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | `pytest` (`9.2.0`+ in `.venv`), `strands-agents-evals>=1.10` (`1.12.1` locked in `[dependency-groups] dev`) |
| **Config file** | `pyproject.toml` (`[tool.pytest.ini_options]`) |
| **Quick run command** | `uv run pytest tests/evals/ -q` |
| **Full suite command** | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q` |
| **Static gates command** | `uv run ruff check strands_code_cli tests scripts && uv run ruff format --check strands_code_cli tests scripts && uv run xenon --max-absolute C strands_code_cli tests scripts && uv run lint-imports && uv lock --check` |
| **Estimated runtime** | ~10 seconds (`tests/evals/`), ~82 seconds (full `tests/ -q` + gates) |

---

## Sampling Rate

- **After every task commit:** Ran `uv run pytest tests/evals/ -q`, `ruff check`, `ruff format --check`, `xenon --max-absolute C`, and `lint-imports`
- **After every plan wave:** Ran `uv run pytest tests/ -q` and verified `git diff ee42ea2 -- strands_code_agent/` empty
- **After `/gsd-verify-work 22` & `/gsd-secure-phase 22`:** Re-audited `sys.monitoring` statement coverage (`623/631 = 98.7%`), full test suite (`2140 passed, 20 deselected`), `-m integration` (`5 skipped`), and all 6 CI gates with zero runtime edits

---

## Per-Task Verification Map

| Task ID | Plan | Wave | Requirement | Threat / Decision Ref | Automated Command | File Exists | Status |
|---------|------|------|-------------|----------------------|-------------------|-------------|--------|
| 22-01-T1 | 22-01 | 1 | EVAL-01 | D-01, T-22-01, T-22-03 | `uv lock --check && uv run pytest tests/ -q` | ✅ `tests/evals/__init__.py` | ✅ green |
| 22-01-T2 | 22-01 | 1 | EVAL-01 | D-02, D-03, D-07, T-22-02, T-22-11, T-22-12 | `uv run pytest tests/evals/test_eval_infra.py -q` | ✅ `tests/evals/test_eval_infra.py` | ✅ green |
| 22-02-T1 | 22-02 | 2 | EVAL-01 | D-02, D-05, T-22-04, T-22-05, T-22-10 | `uv run ruff check scripts/evals && uv run xenon --max-absolute C scripts/evals && uv run lint-imports` | ✅ `scripts/evals/eval_targets.py`, `eval_cases.py` | ✅ green |
| 22-02-T2 | 22-02 | 2 | EVAL-01 | D-05, T-22-04, T-22-05, T-22-06 | `uv run pytest tests/evals/test_eval_offline.py -q` | ✅ `tests/evals/test_eval_offline.py` | ✅ green |
| 22-03-T1 | 22-03 | 3 | EVAL-01 | D-03, D-04, D-06, D-07, T-22-07, T-22-08 | `uv run pytest tests/evals/test_eval_driver.py -q && uv run python scripts/evals/driver.py --offline --suite offline` | ✅ `scripts/evals/driver.py`, `eval_redteam.py`, `tests/evals/test_eval_driver.py` | ✅ green |
| 22-03-T2 | 22-03 | 3 | EVAL-01 | D-06, D-08, T-22-09 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q && uv run pytest tests/evals/test_eval_live.py -m integration -q && uv run ruff check strands_code_cli tests scripts && uv run xenon --max-absolute C strands_code_cli tests scripts && uv run lint-imports && uv lock --check` | ✅ `tests/evals/test_eval_live.py`, `scripts/evals/README.md`, `docs/QUICKSTART.md` | ✅ green |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Nyquist Audit Results (`sys.monitoring`)

Measured with `sys.monitoring.events.LINE` running `uv run pytest tests/evals/ -q` (`56 passed, 5 deselected`) with zero runtime code edits:

| Module | Covered / Total Stmts | Coverage | Unhit Statements Note |
|--------|-----------------------|----------|-----------------------|
| `scripts/evals/eval_cases.py` | `114 / 114` | `100.0%` | `—` |
| `scripts/evals/eval_models.py` | `37 / 37` | `100.0%` | `—` |
| `scripts/evals/driver.py` | `99 / 100` | `99.0%` | Line `233` (`if __name__ == "__main__": raise SystemExit(main())`, verified via `uv run python scripts/evals/driver.py --offline --suite offline`) |
| `scripts/evals/eval_reporting.py` | `66 / 67` | `98.5%` | Non-list `results` empty fallback in `format_stdout_summary` |
| `scripts/evals/eval_targets.py` | `210 / 214` | `98.1%` | Fallback `elif`/`else` interface labels in `_review_interface_from_printed` |
| `scripts/evals/eval_telemetry.py` | `52 / 53` | `98.1%` | Line `18` (`global _GLOBAL_TELEMETRY` declaration) |
| `scripts/evals/eval_redteam.py` | `45 / 46` | `97.8%` | Line `159` (`mkdtemp` fallback when `workspace_root=None`, bypassed safely by `TemporaryDirectory` in `driver.py` and `tmp_path` in tests) |
| **Total (`scripts/evals/*.py`)** | **`623 / 631`** | **`98.7%`** | All functional & security paths covered cleanly |

---

## Wave 0 Requirements

- [x] `tests/evals/__init__.py` — package init created in `22-01-T1`
- [x] `tests/evals/test_eval_infra.py` — offline contract suite covering `[dependency-groups] dev` grouping, `STRANDS_EVAL_*` scrubbing, 6-provider model resolution, OTEL span cleanup, recursive depth/cycle-bounded credential scrubbing, terminal line-spoof sanitization, and `0o600` arbitrary-ancestor symlink-refused report writing

---

## Manual-Only Verifications

| Behavior | Requirement | Why Manual / Opt-in Live | Test Instructions |
|----------|-------------|--------------------------|-------------------|
| Live multi-provider judge & red-team smoke run | EVAL-01 (`D-06`) | Requires live provider API credentials & incurs LLM inference cost | `STRANDS_EVAL_LIVE=1 STRANDS_EVAL_MODEL=... STRANDS_EVAL_JUDGE_MODEL=... STRANDS_EVAL_ATTACKER_MODEL=... uv run pytest tests/evals/test_eval_live.py -m integration -q` |

---

## Validation Sign-Off

- [x] All tasks have `<automated>` verify entries wired in `22-01`, `22-02`, and `22-03`
- [x] Sampling continuity maintained after every task, wave, UAT fix, and security fix
- [x] `D-24` (`strands_code_agent/` untouched) and restricted-module invariants preserved
- [x] `nyquist_compliant: true` updated during `/gsd-validate-phase 22` (`98.7%` across `scripts/evals/*.py`)

**Approval:** validated 2026-11-28 (`56/56` eval tests, `2140` default suite, `5` integration skipped, `6/6` CI gates green)
