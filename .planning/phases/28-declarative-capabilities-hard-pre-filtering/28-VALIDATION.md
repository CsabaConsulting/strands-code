---
phase: 28
slug: declarative-capabilities-hard-pre-filtering
status: draft
nyquist_compliant: true
wave_0_complete: true
created: 2026-12-01
updated: 2026-12-01
---

# Phase 28 — Validation Strategy

> Per-phase Nyquist validation contract for Waves 1–2 (`ROUTE-06`, `ROUTE-07`).

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | `pytest` (`9.2.0`+ in `.venv`), `import-linter>=2.17`, `radon` / `xenon`, `ruff>=0.17.1` |
| **Config file** | `pyproject.toml` (`[tool.pytest.ini_options]`, `[tool.ruff]`, `[tool.importlinter]`) |
| **Quick run command** | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/model/ tests/ui/test_attachments.py tests/routing/test_routing.py tests/loop/test_loop_routing.py tests/loop/test_btw.py tests/cost/test_cost_context.py -q` |
| **Full suite command** | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q && HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/rig/ tests/cost/test_cost_context.py -q` |
| **Static gates command** | `uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports && uv lock --check && test -z "$(git diff ee42ea2 -- strands_code_agent/)"` |
| **Estimated runtime** | ~15 seconds (targeted Phase 28 suite), ~70 seconds (full `tests/` + `tests/rig/` + static CI gates) |

---

## Sampling Rate

- **After every task commit:** Run the targeted `pytest` command for the task's modified modules plus `ruff check`, `xenon --max-absolute B`, and `lint-imports`.
- **After Wave 1 (`28-01`, `28-02` parallel):** Confirm `ROUTE-06` capability/override/history/limit suites and `ROUTE-07` zero-file-read `inspect_turn_attachments()` suite + restricted-module hygiene pass cleanly before Wave 2 (`28-03`).
- **After Wave 2 (`28-03`):** Run full `tests/` + `tests/rig/` + `tests/cost/test_cost_context.py` + all static CI gates (`ruff check`, `ruff format --check`, `xenon --max-absolute B`, `lint-imports`, `uv lock --check`, `D-24`).

---

## Per-Task Verification Map

| Task ID | Plan | Wave | Requirement | Decision Ref | Automated Command | Status |
|---|---|---|---|---|---|---|
| 28-01-T1 | 28-01 | 1 | ROUTE-06 | D-01 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/model/ tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli/model strands_code_cli/cost/cost_context.py && uv run --group dev xenon --max-absolute B strands_code_cli/model strands_code_cli/cost/cost_context.py && uv run --group dev lint-imports` | ⬜ pending |
| 28-01-T2 | 28-01 | 1 | ROUTE-06 | D-01 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/model/ tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports && test -z "$(git diff ee42ea2 -- strands_code_agent/)"` | ⬜ pending |
| 28-02-T1 | 28-02 | 1 | ROUTE-07 | D-02 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ui/test_attachments.py tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli/dispatch/attachments.py && uv run --group dev xenon --max-absolute B strands_code_cli/dispatch/attachments.py && uv run --group dev lint-imports` | ⬜ pending |
| 28-02-T2 | 28-02 | 1 | ROUTE-07 | D-02 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ui/test_attachments.py tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports && test -z "$(git diff ee42ea2 -- strands_code_agent/)"` | ⬜ pending |
| 28-03-T1 | 28-03 | 2 | ROUTE-06, ROUTE-07 | D-01, D-03, D-04, D-05 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/routing/test_routing.py tests/loop/test_loop_routing.py tests/loop/test_btw.py tests/ui/test_attachments.py tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli/routing/core.py strands_code_cli/dispatch/attachments.py strands_code_cli/loop/routing_hook.py strands_code_cli/loop/core.py strands_code_cli/loop/btw.py && uv run --group dev xenon --max-absolute B strands_code_cli/routing/core.py strands_code_cli/dispatch/attachments.py strands_code_cli/loop/routing_hook.py strands_code_cli/loop/core.py strands_code_cli/loop/btw.py && uv run --group dev lint-imports` | ⬜ pending |
| 28-03-T2 | 28-03 | 2 | ROUTE-06, ROUTE-07 | D-01..D-05 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q && HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/rig/ tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports && uv lock --check && test -z "$(git diff ee42ea2 -- strands_code_agent/)"` | ⬜ pending |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Wave 0 Requirements

Existing infrastructure covers all static, unit, rig, and restricted-module hygiene test tooling (`uv sync --locked --all-extras --group dev`).

---

## Validation Sign-Off

- [x] All tasks have `<automated>` verify commands
- [x] Sampling continuity: no 3 consecutive tasks without automated verification
- [ ] `28-01`, `28-02`, and `28-03` executed and all regression tests pass after final edit
- [ ] `ruff check`, `ruff format --check`, `xenon --max-absolute B`, `lint-imports` (`5/5`), `uv lock --check`, and `D-24` green
- [ ] **Approval:** ⬜ pending execution
