---
phase: 25
slug: repl-loop-subagent-history-cost-session
status: draft
nyquist_compliant: false
wave_0_complete: true
created: 2026-11-30
updated: 2026-11-30
---

# Phase 25 — Validation Strategy

> Per-phase Nyquist validation contract for Waves 1–2 (`LOOP-07`, `LOOP-08`, `COST-03`, `HIST-01`, `SESS-02`).

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | `pytest` (`9.2.0`+ in `.venv`), `import-linter>=2.15`, `radon` / `xenon`, `ruff>=0.17.1` |
| **Config file** | `pyproject.toml` (`[tool.pytest.ini_options]`, `[tool.ruff]`, `[tool.importlinter]`) |
| **Quick run command** | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/cost/ tests/session/test_session_index.py tests/model/test_model_switch.py tests/loop/ tests/entry/test_subagent.py tests/policy/test_policy_gate.py tests/memory/test_memory_curate.py -q` |
| **Full suite command** | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q && HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/rig/ -q` |
| **Static gates command** | `uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports && uv lock --check && test -z "$(git diff ee42ea2 -- strands_code_agent/)"` |
| **Estimated runtime** | ~8 seconds (targeted Phase 25 suite), ~85 seconds (full `tests/` + `tests/rig/` + static CI gates) |

---

## Sampling Rate

- **After every task commit:** Run the targeted `pytest` command for the task's modified test files plus `uv run --group dev xenon --max-absolute B` on the touched source and test files.
- **After every plan wave:** Run `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q`, `uv run --group dev lint-imports`, `uv run --group dev ruff check strands_code_cli tests scripts`, restricted-module hygiene (`tests/cost/test_cost_context.py`), and verify `git diff ee42ea2 -- strands_code_agent/` is empty (`D-24`).
- **After Wave 2 completion:** Run full `tests/` + `tests/rig/` + all static CI gates (`ruff check`, `ruff format --check`, `xenon --max-absolute B`, `lint-imports`, `uv lock --check`, `D-24`).

---

## Per-Task Verification Map

| Task ID | Plan | Wave | Requirement | Decision Ref | Automated Command | Status |
|---------|------|------|-------------|--------------|-------------------|--------|
| 25-01-T1 | 25-01 | 1 | COST-03 | D-03 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/cost/test_cost_context.py -q && uv run --group dev xenon --max-absolute B strands_code_cli/cost/cost_context.py tests/cost/test_cost_context.py` | ⬜ pending |
| 25-01-T2 | 25-01 | 1 | COST-03 | D-03 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/cost/ -q && uv run --group dev xenon --max-absolute B strands_code_cli/cost/live_pricing.py strands_code_cli/cost/cost_context.py tests/cost/test_live_pricing.py tests/cost/test_cost_context.py` | ⬜ pending |
| 25-01-T3 | 25-01 | 1 | SESS-02 | D-05 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/session/test_session_index.py tests/cost/ -q && uv run ruff check strands_code_cli/cost strands_code_cli/session tests/cost tests/session && uv run ruff format --check strands_code_cli/cost strands_code_cli/session tests/cost tests/session && uv run --group dev xenon --max-absolute B strands_code_cli/cost strands_code_cli/session tests/cost tests/session && uv run --group dev lint-imports` | ⬜ pending |
| 25-02-T1 | 25-02 | 1 | HIST-01 | D-04 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/model/test_model_switch.py -q && uv run --group dev xenon --max-absolute B strands_code_cli/model/history.py tests/model/test_model_switch.py` | ⬜ pending |
| 25-02-T2 | 25-02 | 1 | HIST-01 | D-04 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/loop/test_btw.py tests/model/test_model_switch.py -q && uv run ruff check strands_code_cli/model/history.py strands_code_cli/loop/btw.py tests/model/test_model_switch.py tests/loop/test_btw.py && uv run ruff format --check strands_code_cli/model/history.py strands_code_cli/loop/btw.py tests/model/test_model_switch.py tests/loop/test_btw.py && uv run --group dev xenon --max-absolute B strands_code_cli/model/history.py strands_code_cli/loop/btw.py tests/model/test_model_switch.py tests/loop/test_btw.py && uv run --group dev lint-imports` | ⬜ pending |
| 25-03-T1 | 25-03 | 2 | LOOP-07 | D-01 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/entry/test_subagent.py tests/policy/test_policy_gate.py tests/loop/test_loop_cancel.py -q && uv run --group dev xenon --max-absolute B strands_code_cli/loop/subagent.py strands_code_cli/policy/policy_gate.py strands_code_cli/loop/core.py tests/entry/test_subagent.py tests/policy/test_policy_gate.py tests/loop/test_loop_cancel.py` | ⬜ pending |
| 25-03-T2 | 25-03 | 2 | LOOP-07 | D-01 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/loop/test_btw.py tests/loop/test_loop_cancel.py tests/loop/test_plan_cancel.py -q && uv run --group dev xenon --max-absolute B strands_code_cli/loop/pump.py strands_code_cli/loop/core.py tests/loop/test_btw.py tests/loop/test_loop_cancel.py tests/loop/test_plan_cancel.py && uv run --group dev lint-imports` | ⬜ pending |
| 25-03-T3 | 25-03 | 2 | LOOP-08 | D-02 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/memory/test_memory_curate.py tests/loop/test_plan_cancel.py -q && uv run --group dev xenon --max-absolute B strands_code_cli/memory/memory_modes.py strands_code_cli/loop/memory_review.py strands_code_cli/loop/core.py tests/memory/test_memory_curate.py tests/loop/test_plan_cancel.py` | ⬜ pending |
| 25-03-T4 | 25-03 | 2 | LOOP-07, LOOP-08, COST-03, HIST-01, SESS-02 | D-01..D-05 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q && HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/rig/ -q && uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports && uv lock --check && test -z "$(git diff ee42ea2 -- strands_code_agent/)"` | ⬜ pending |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Wave 0 Requirements

Existing infrastructure covers all Phase 25 test files (`tests/cost/`, `tests/session/`, `tests/model/`, `tests/loop/`, `tests/entry/`, `tests/policy/`, `tests/memory/`) with zero new packages or test frameworks needed.

---

## Validation Sign-Off

- [x] All tasks have `<automated>` verify entries wired across Waves 1–2
- [x] Wave 1 (`25-01`, `25-02`) files are strictly disjoint for parallel execution
- [x] `D-24` (`strands_code_agent/` untouched) and restricted-module invariants (`tests/cost/test_cost_context.py`) preserved
- [x] All 5 `import-linter` contracts (`lint-imports`) and `xenon --max-absolute B` (`CC <= 10`) wired per wave
- [ ] `nyquist_compliant: true` updated upon Wave 2 completion and full suite verification
