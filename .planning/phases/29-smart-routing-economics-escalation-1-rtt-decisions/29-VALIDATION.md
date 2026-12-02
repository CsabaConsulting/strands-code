---
phase: 29
slug: smart-routing-economics-escalation-1-rtt-decisions
status: pending
nyquist_compliant: true
wave_0_complete: true
created: 2026-12-01
updated: 2026-12-01
---

# Phase 29 — Validation Strategy

> Per-phase Nyquist validation contract for Waves 1–2 (`ROUTE-08`, `ROUTE-09`, `ROUTE-10`).

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | `pytest` (`9.2.0`+ in `.venv`), `import-linter>=2.17`, `radon` / `xenon`, `ruff>=0.17.1` |
| **Config file** | `pyproject.toml` (`[tool.pytest.ini_options]`, `[tool.ruff]`, `[tool.importlinter]`) |
| **Quick run command** | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/routing/ tests/loop/test_loop_routing.py tests/loop/test_btw.py tests/cost/test_cost_context.py -q` |
| **Full suite command** | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q && HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/rig/ tests/cost/test_cost_context.py -q` |
| **Static gates command** | `uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports && uv lock --check && test -z "$(git diff ee42ea2 -- strands_code_agent/)"` |
| **Estimated runtime** | ~15 seconds (targeted Phase 29 suite), ~70 seconds (full `tests/` + `tests/rig/` + static CI gates) |

---

## Sampling Rate

- **After every task commit:** Run the targeted `pytest` command for the task's modified modules plus `ruff check`, `xenon --max-absolute B`, and `lint-imports`.
- **After Wave 1 (`29-01`, `29-02` parallel):** Confirm `ROUTE-08` SAAR/`switch_margin` + `ROUTE-09` escalation metadata/loop lifecycle (`29-01`) and `ROUTE-10` per-question `allow_unlisted_choices` / `Uncertain` transport conversion (`29-02`) pass cleanly before Wave 2 (`29-03`).
- **After Wave 2 (`29-03`):** Run full `tests/` + `tests/rig/` + `tests/cost/test_cost_context.py` + all static CI gates (`ruff check`, `ruff format --check`, `xenon --max-absolute B`, `lint-imports`, `uv lock --check`, `D-24`).

---

## Per-Task Verification Map

| Task ID | Plan | Wave | Requirement | Decision Ref | Automated Command | Status |
|---|---|---|---|---|---|---|
| 29-01-T1 | 29-01 | 1 | ROUTE-08 | D-01, D-02 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/routing/test_routing_strategy.py tests/routing/test_routing.py tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli/routing/strategy.py strands_code_cli/routing/validate.py strands_code_cli/routing/questions.py strands_code_cli/routing/core.py && uv run --group dev xenon --max-absolute B strands_code_cli/routing/strategy.py strands_code_cli/routing/validate.py strands_code_cli/routing/questions.py strands_code_cli/routing/core.py && uv run --group dev lint-imports` | ⬜ pending |
| 29-01-T2 | 29-01 | 1 | ROUTE-08, ROUTE-09 | D-01, D-02, D-03 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/routing/test_routing.py tests/loop/test_loop_routing.py tests/loop/test_btw.py tests/loop/test_loop_cancel.py tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli/routing/questions.py strands_code_cli/routing/core.py strands_code_cli/loop/routing_hook.py strands_code_cli/loop/core.py && uv run --group dev xenon --max-absolute B strands_code_cli/routing/questions.py strands_code_cli/routing/core.py strands_code_cli/loop/routing_hook.py strands_code_cli/loop/core.py && uv run --group dev lint-imports` | ⬜ pending |
| 29-01-T3 | 29-01 | 1 | ROUTE-08, ROUTE-09 | D-01..D-03 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/routing/test_routing_strategy.py tests/routing/test_routing.py tests/loop/test_loop_routing.py tests/loop/test_btw.py tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports` | ⬜ pending |
| 29-02-T1 | 29-02 | 1 | ROUTE-10 | D-04, D-05 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/routing/test_routing_transports.py tests/routing/test_routing.py -q && uv run --group dev ruff check strands_code_cli/routing/transports.py && uv run --group dev xenon --max-absolute B strands_code_cli/routing/transports.py && uv run --group dev lint-imports` | ⬜ pending |
| 29-02-T2 | 29-02 | 1 | ROUTE-10 | D-04, D-05 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/routing/test_routing_transports.py -q && uv run --group dev ruff check strands_code_cli/routing/transports.py tests/routing/test_routing_transports.py && uv run --group dev ruff format --check strands_code_cli/routing/transports.py tests/routing/test_routing_transports.py && uv run --group dev xenon --max-absolute B strands_code_cli/routing/transports.py tests/routing/test_routing_transports.py && uv run --group dev lint-imports` | ⬜ pending |
| 29-03-T1 | 29-03 | 2 | ROUTE-10 | D-04, D-05 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/routing/test_routing_transports.py tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli/routing/questions.py strands_code_cli/routing/core.py && uv run --group dev xenon --max-absolute B strands_code_cli/routing/questions.py strands_code_cli/routing/core.py && uv run --group dev lint-imports` | ⬜ pending |
| 29-03-T2 | 29-03 | 2 | ROUTE-10 | D-04, D-05 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/routing/ tests/loop/ tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports` | ⬜ pending |
| 29-03-T3 | 29-03 | 2 | ROUTE-08, ROUTE-09, ROUTE-10 | D-01..D-05 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q && HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/rig/ tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports && uv lock --check && test -z "$(git diff ee42ea2 -- strands_code_agent/)"` | ⬜ pending |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Wave 0 Requirements

Existing infrastructure covers all static, unit, rig, and restricted-module hygiene test tooling (`uv sync --locked --all-extras --group dev`).

---

## Validation Sign-Off

- [x] All tasks have `<automated>` verify commands
- [x] Sampling continuity: no 3 consecutive tasks without automated verification
- [ ] `29-01`, `29-02`, and `29-03` executed and all regression tests pass after final edit
- [ ] `ruff check`, `ruff format --check`, `xenon --max-absolute B`, `lint-imports` (`5/5`), `uv lock --check`, and `D-24` green
- [ ] **Approval:** ⬜ pending
