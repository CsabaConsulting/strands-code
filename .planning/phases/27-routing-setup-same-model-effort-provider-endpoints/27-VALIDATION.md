---
phase: 27
slug: routing-setup-same-model-effort-provider-endpoints
status: draft
nyquist_compliant: true
wave_0_complete: true
created: 2026-12-01
updated: 2026-12-01
---

# Phase 27 — Validation Strategy

> Per-phase Nyquist validation contract for Waves 1–2 (`ROUTE-04`, `ROUTE-05`, `MODEL-10`).

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | `pytest` (`9.2.0`+ in `.venv`), `import-linter>=2.17`, `radon` / `xenon`, `ruff>=0.17.1` |
| **Config file** | `pyproject.toml` (`[tool.pytest.ini_options]`, `[tool.ruff]`, `[tool.importlinter]`) |
| **Quick run command** | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/routing/ tests/dispatch/test_router_setup.py tests/dispatch/test_cli_entry.py tests/model/ tests/entry/test_first_run.py tests/entry/test_subagent.py tests/loop/test_loop_routing.py tests/loop/test_btw.py tests/cost/test_cost_context.py -q` |
| **Full suite command** | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q && HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/rig/ tests/cost/test_cost_context.py -q` |
| **Static gates command** | `uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports && uv lock --check && test -z "$(git diff ee42ea2 -- strands_code_agent/)"` |
| **Estimated runtime** | ~12 seconds (targeted Phase 27 suite), ~68 seconds (full `tests/` + `tests/rig/` + static CI gates) |

---

## Sampling Rate

- **After every task commit:** Run the targeted `pytest` command for the task's modified modules plus `ruff check`, `xenon --max-absolute B`, and `lint-imports`.
- **After Wave 1 (`27-01`, `27-02` parallel):** Confirm both `MODEL-10` and `ROUTE-05` suites plus restricted-module hygiene (`tests/cost/test_cost_context.py`) and static gates pass cleanly before Wave 2 (`27-03`).
- **After Wave 2 (`27-03`):** Run full `tests/` + `tests/rig/` + `tests/cost/test_cost_context.py` + all static CI gates (`ruff check`, `ruff format --check`, `xenon --max-absolute B`, `lint-imports`, `uv lock --check`, `D-24`) + both todo archival checks.

---

## Per-Task Verification Map

| Task ID | Plan | Wave | Requirement | Decision Ref | Automated Command | Status |
|---------|------|------|-------------|--------------|-------------------|--------|
| 27-01-T1 | 27-01 | 1 | MODEL-10 | D-04 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/model/test_model_switch.py tests/dispatch/test_cli_entry.py tests/entry/test_subagent.py -q && uv run --group dev ruff check strands_code_cli/model strands_code_cli/dispatch/model_picker.py strands_code_cli/entry/main.py strands_code_cli/loop/subagent.py && uv run --group dev xenon --max-absolute B strands_code_cli/model strands_code_cli/dispatch/model_picker.py strands_code_cli/entry/main.py strands_code_cli/loop/subagent.py && uv run --group dev lint-imports` | ⬜ pending |
| 27-01-T2 | 27-01 | 1 | MODEL-10 | D-04, D-05 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/model/ tests/entry/ tests/dispatch/test_cli_entry.py tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports && test -z "$(git diff ee42ea2 -- strands_code_agent/)"` | ⬜ pending |
| 27-02-T1 | 27-02 | 1 | ROUTE-05 | D-02, D-03 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/dispatch/test_router_setup.py tests/routing/test_routing_strategy.py tests/routing/test_routing.py -q && uv run --group dev ruff check strands_code_cli/model/provider_id.py strands_code_cli/routing strands_code_cli/dispatch/route_setup.py && uv run --group dev xenon --max-absolute B strands_code_cli/model/provider_id.py strands_code_cli/routing strands_code_cli/dispatch/route_setup.py && uv run --group dev lint-imports` | ⬜ pending |
| 27-02-T2 | 27-02 | 1 | ROUTE-05 | D-02, D-03 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/dispatch/test_router_setup.py tests/routing/ tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports` | ⬜ pending |
| 27-03-T1 | 27-03 | 2 | ROUTE-04, MODEL-10 | D-01, D-04 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/routing/test_routing.py tests/loop/test_loop_routing.py tests/loop/test_btw.py tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli/routing/core.py strands_code_cli/loop/routing_hook.py strands_code_cli/loop/core.py && uv run --group dev xenon --max-absolute B strands_code_cli/routing/core.py strands_code_cli/loop/routing_hook.py strands_code_cli/loop/core.py && uv run --group dev lint-imports` | ⬜ pending |
| 27-03-T2 | 27-03 | 2 | ROUTE-04, MODEL-10 | D-01..D-05 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q && HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/rig/ tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports && uv lock --check && test -z "$(git diff ee42ea2 -- strands_code_agent/)"` | ⬜ pending |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Wave 0 Requirements

Existing infrastructure covers all static, unit, rig, and restricted-module hygiene test tooling (`uv sync --locked --all-extras --group dev`).

---

## Validation Sign-Off

- [x] All tasks have `<automated>` verify commands
- [x] Sampling continuity: no 3 consecutive tasks without automated verification
- [ ] `27-01`, `27-02`, and `27-03` executed and all regression tests pass after final edit
- [ ] `ruff check`, `ruff format --check`, `xenon --max-absolute B`, `lint-imports` (`5/5`), `uv lock --check`, and `D-24` green
- [ ] **Approval:** ⬜ pending execution
