---
phase: 26
slug: sandbox-box-init-skills-slash-dispatch
status: draft
nyquist_compliant: true
wave_0_complete: true
created: 2026-12-01
updated: 2026-12-01
---

# Phase 26 — Validation Strategy

> Per-phase Nyquist validation contract for Waves 1–2 (`SANDBOX-03`, `SKILL-05`, `DISP-01`).

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | `pytest` (`9.2.0`+ in `.venv`), `import-linter>=2.17`, `radon` / `xenon`, `ruff>=0.17.1` |
| **Config file** | `pyproject.toml` (`[tool.pytest.ini_options]`, `[tool.ruff]`, `[tool.importlinter]`) |
| **Quick run command** | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/sandbox/test_box.py tests/memory/test_marketplace.py tests/memory/test_skills.py tests/memory/test_memory_curate.py tests/loop/test_loop_routing.py tests/cost/test_cost_context.py -q` |
| **Full suite command** | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q && HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/rig/ -q` |
| **Static gates command** | `uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports && uv lock --check && test -z "$(git diff ee42ea2 -- strands_code_agent/)"` |
| **Estimated runtime** | ~8 seconds (targeted Phase 26 suite), ~60 seconds (full `tests/` + `tests/rig/` + static CI gates) |

---

## Sampling Rate

- **After every task commit:** Run the targeted `pytest` command for the task's modified modules plus `ruff check` and `xenon --max-absolute B` on touched files.
- **After Wave 1 (`26-01`):** Confirm `tests/sandbox/ -q`, `ruff`, `xenon`, and `lint-imports` pass cleanly for `SANDBOX-03` (`D-01`, `D-02`, `D-05`).
- **After Wave 2 (`26-02`):** Run full `tests/` + `tests/rig/` + restricted-module hygiene (`tests/cost/test_cost_context.py`) + all static CI gates (`ruff check`, `ruff format --check`, `xenon --max-absolute B`, `lint-imports`, `uv lock --check`, `D-24`) + todo archival verification.

---

## Per-Task Verification Map

| Task ID | Plan | Wave | Requirement | Decision Ref | Automated Command | Status |
|---------|------|------|-------------|--------------|-------------------|--------|
| 26-01-T1 | 26-01 | 1 | SANDBOX-03 | D-01, D-02 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/sandbox/test_box.py -q && uv run --group dev ruff check strands_code_cli/sandbox && uv run --group dev xenon --max-absolute B strands_code_cli/sandbox && uv run --group dev lint-imports` | ⬜ pending |
| 26-01-T2 | 26-01 | 1 | SANDBOX-03 | D-01, D-02, D-05 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/sandbox/ -q && uv run --group dev ruff check strands_code_cli/sandbox tests/sandbox && uv run --group dev ruff format --check strands_code_cli/sandbox tests/sandbox && uv run --group dev xenon --max-absolute B strands_code_cli/sandbox tests/sandbox && uv run --group dev lint-imports` | ⬜ pending |
| 26-02-T1 | 26-02 | 2 | SKILL-05 | D-04 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/memory/test_marketplace.py tests/memory/test_skills.py -q && uv run --group dev ruff check strands_code_cli/memory tests/memory && uv run --group dev xenon --max-absolute B strands_code_cli/memory tests/memory && uv run --group dev lint-imports` | ⬜ pending |
| 26-02-T2 | 26-02 | 2 | DISP-01, SKILL-05 | D-03, D-04 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q && HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/rig/ -q && uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports && uv lock --check && test -z "$(git diff ee42ea2 -- strands_code_agent/)"` | ⬜ pending |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Wave 0 Requirements

Existing infrastructure covers all static, unit, rig, and restricted-module hygiene test tooling (`uv sync --locked --all-extras --group dev`).

---

## Validation Sign-Off

- [x] All tasks have `<automated>` verify commands
- [x] Sampling continuity: no 3 consecutive tasks without automated verification
- [ ] `26-01` & `26-02` executed and all regression tests pass after final edit
- [ ] `ruff check`, `ruff format --check`, `xenon --max-absolute B`, `lint-imports` (`5/5`), `uv lock --check`, and `D-24` green
- [ ] **Approval:** ⬜ pending execution
