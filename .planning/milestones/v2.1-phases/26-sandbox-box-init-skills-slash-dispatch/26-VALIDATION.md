---
phase: 26
slug: sandbox-box-init-skills-slash-dispatch
status: validated
nyquist_compliant: true
wave_0_complete: true
created: 2026-12-01
updated: 2026-12-01
validated: 2026-12-01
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
| **Estimated runtime** | ~10 seconds (targeted Phase 26 suite), ~65 seconds (full `tests/` + `tests/rig/` + static CI gates) |

---

## Sampling Rate

- **After every task commit:** Run the targeted `pytest` command for the task's modified modules plus `ruff check` and `xenon --max-absolute B` on touched files.
- **After Wave 1 (`26-01`):** Confirmed `tests/sandbox/ -q` (`58 passed, 1 deselected`), `ruff`, `xenon`, and `lint-imports` passed cleanly for `SANDBOX-03` (`D-01`, `D-02`, `D-05`).
- **After Wave 2 (`26-02`):** Confirmed full `tests/` + `tests/rig/` + restricted-module hygiene (`tests/cost/test_cost_context.py`) + all static CI gates (`ruff check`, `ruff format --check`, `xenon --max-absolute B`, `lint-imports`, `uv lock --check`, `D-24`) + todo archival.
- **After `/gsd-verify-work 26` & `/gsd-secure-phase 26`:** Audited `sys.monitoring.events.LINE` coverage across all `9` Phase 26 modified runtime modules (`2,254 / 2,347 = 96.0%` overall, `125 / 126 = 99.2%` across Phase 26 changed executable statements after adding test-only coverage in `tests/sandbox/test_box.py` and `tests/memory/test_skills.py` — remaining single line `memory/skills.py:291` is an unreachable defense-in-depth symlink check behind `resolve()`), full test suite (`2278 passed, 20 deselected` + `53 passed` rig + `100 passed` cost hygiene), and all static CI gates with zero runtime edits.

---

## Per-Task Verification Map

| Task ID | Plan | Wave | Requirement | Decision Ref | Automated Command | Status |
|---------|------|------|-------------|--------------|-------------------|--------|
| 26-01-T1 | 26-01 | 1 | SANDBOX-03 | D-01, D-02 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/sandbox/test_box.py -q && uv run --group dev ruff check strands_code_cli/sandbox && uv run --group dev xenon --max-absolute B strands_code_cli/sandbox && uv run --group dev lint-imports` | ✅ green |
| 26-01-T2 | 26-01 | 1 | SANDBOX-03 | D-01, D-02, D-05 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/sandbox/ -q && uv run --group dev ruff check strands_code_cli/sandbox tests/sandbox && uv run --group dev ruff format --check strands_code_cli/sandbox tests/sandbox && uv run --group dev xenon --max-absolute B strands_code_cli/sandbox tests/sandbox && uv run --group dev lint-imports` | ✅ green |
| 26-02-T1 | 26-02 | 2 | SKILL-05 | D-04 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/memory/test_marketplace.py tests/memory/test_skills.py -q && uv run --group dev ruff check strands_code_cli/memory tests/memory && uv run --group dev xenon --max-absolute B strands_code_cli/memory tests/memory && uv run --group dev lint-imports` | ✅ green |
| 26-02-T2 | 26-02 | 2 | DISP-01, SKILL-05 | D-03, D-04 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q && HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/rig/ -q && uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports && uv lock --check && test -z "$(git diff ee42ea2 -- strands_code_agent/)"` | ✅ green |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Nyquist Audit Results (`sys.monitoring`)

Measured with `sys.monitoring.events.LINE` against `tests/` (`2278 passed, 20 deselected`) with zero runtime edits (added `test_first_non_writable_tool_accepts_none_and_single_path` in `tests/sandbox/test_box.py` and `test_local_remove_entry_path_edge_cases` in `tests/memory/test_skills.py`):

| Module | Covered / Total Stmts | Coverage | Phase 26 Changed Stmts | Note |
|---|---|---|---|---|
| `strands_code_cli/sandbox/providers.py` | `374 / 378` | `98.9%` | `55 / 55` (`100.0%`) | `100.0%` of Phase 26 changed lines |
| `strands_code_cli/sandbox/render.py` | `115 / 117` | `98.3%` | `3 / 3` (`100.0%`) | `100.0%` of Phase 26 changed lines |
| `strands_code_cli/memory/_github.py` | `170 / 174` | `97.7%` | `19 / 19` (`100.0%`) | `100.0%` of Phase 26 changed lines |
| `strands_code_cli/memory/skills.py` | `173 / 182` | `95.1%` | `19 / 20` (`95.0%`) | `skills.py:291` (`return None` if `(self.skills_dir / entry_resolved.name).is_symlink()`) is unreachable behind `L282` `resolve()` + `L288` parent check (`100%` reachable) |
| `strands_code_cli/memory/_lock.py` | `170 / 174` | `97.7%` | `0 / 0` | Changed continuation string literal (`_lock.py:275`) inside covered `L274` `warnings.append(...)` verified by `test_symlinked_marketplace_skill_warning_advises_removing_symlink` |
| `strands_code_cli/dispatch/skills_cmd.py` | `302 / 307` | `98.4%` | `9 / 9` (`100.0%`) | `100.0%` of Phase 26 changed lines |
| `strands_code_cli/dispatch/memory_cmd.py` | `143 / 147` | `97.3%` | `9 / 9` (`100.0%`) | `100.0%` of Phase 26 changed lines |
| `strands_code_cli/loop/memory_review.py` | `208 / 233` | `89.3%` | `7 / 7` (`100.0%`) | `100.0%` of Phase 26 changed lines |
| `strands_code_cli/loop/core.py` | `599 / 635` | `94.3%` | `4 / 4` (`100.0%`) | `100.0%` of Phase 26 changed lines |
| **Total (`9` Phase 26 modules)** | **`2,254 / 2,347`** | **`96.0%`** | **`125 / 126` (`99.2%`)** | **`100.0%` of reachable changed statements (`0` runtime edits)** |

---

## Wave 0 Requirements

Existing infrastructure covers all static, unit, rig, and restricted-module hygiene test tooling (`uv sync --locked --all-extras --group dev`).

---

## Validation Sign-Off

- [x] All tasks have `<automated>` verify commands
- [x] Sampling continuity: no 3 consecutive tasks without automated verification
- [x] `26-01` & `26-02` executed and all regression tests pass after final edit
- [x] `ruff check`, `ruff format --check`, `xenon --max-absolute B`, `lint-imports` (`5/5`), `uv lock --check`, and `D-24` green
- [x] **Approval:** validated 2026-12-01
