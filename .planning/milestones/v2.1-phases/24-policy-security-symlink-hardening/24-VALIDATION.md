---
phase: 24
slug: policy-security-symlink-hardening
status: validated
nyquist_compliant: true
wave_0_complete: true
created: 2026-11-29
updated: 2026-11-29
validated: 2026-11-29
---

# Phase 24 — Validation Strategy

> Per-phase Nyquist validation contract for Waves 1–2 (`SEC-01`..`SEC-04`).

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | `pytest` (`9.2.0`+ in `.venv`), `import-linter>=2.15`, `radon` / `xenon`, `ruff>=0.17.1` |
| **Config file** | `pyproject.toml` (`[tool.pytest.ini_options]`, `[tool.ruff]`, `[tool.importlinter]`) |
| **Quick run command** | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/policy/ tests/test_platform_io.py tests/ui/test_attachments.py tests/memory/test_memory_curate.py -q` |
| **Full suite command** | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q && uv run pytest tests/rig/ -q` |
| **Static gates command** | `uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports && uv lock --check && test -z "$(git diff ee42ea2 -- strands_code_agent/)"` |
| **Estimated runtime** | ~4 seconds (targeted policy/symlink tests), ~80 seconds (full `tests/` + `tests/rig/` + static CI gates) |

---

## Sampling Rate

- **After every task commit:** Run the targeted `pytest` command for the task's modified test files plus `uv run --group dev xenon --max-absolute B` on the touched source and test files.
- **After every plan wave:** Run `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q`, `uv run --group dev lint-imports`, `uv run --group dev ruff check strands_code_cli tests scripts`, and verify `git diff ee42ea2 -- strands_code_agent/` is empty (`D-24`).
- **After Wave 2 completion:** Run full `tests/` + `tests/rig/` + all static CI gates (`ruff check`, `ruff format --check`, `xenon --max-absolute B`, `lint-imports`, `uv lock --check`, `D-24`).
- **After `/gsd-verify-work 24` & `/gsd-secure-phase 24`:** Re-audited `sys.monitoring` statement coverage (`1,657/1,787 = 92.7%` across all `6` Phase 24 modified modules; `100.0%` across all reachable Phase 24 newly-authored helpers), full test suite (`2204 passed, 20 deselected` + `53 passed` rig tests), and all static CI gates with zero runtime edits.

---

## Per-Task Verification Map

| Task ID | Plan | Wave | Requirement | Decision Ref | Automated Command | Status |
|---------|------|------|-------------|--------------|-------------------|--------|
| 24-01-T1 | 24-01 | 1 | SEC-01 | D-01 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/policy/test_policy.py tests/policy/test_tool_surface.py tests/policy/test_diff_gate.py -q && uv run --group dev xenon --max-absolute B strands_code_cli/policy/scope.py strands_code_cli/policy/core.py` | ✅ green |
| 24-01-T2 | 24-01 | 1 | SEC-02 | D-02 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/policy/test_policy.py -q && uv run --group dev xenon --max-absolute B strands_code_cli/policy/core.py` | ✅ green |
| 24-01-T3 | 24-01 | 1 | SEC-03 | D-03 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/policy/ -q && uv run --group dev ruff check strands_code_cli/policy tests/policy && uv run --group dev ruff format --check strands_code_cli/policy tests/policy && uv run --group dev xenon --max-absolute B strands_code_cli/policy tests/policy && uv run --group dev lint-imports` | ✅ green |
| 24-02-T1 | 24-02 | 2 | SEC-04 | D-04 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/test_platform_io.py tests/ui/test_attachments.py tests/memory/test_memory_curate.py tests/memory/test_memory_file.py -q && uv run --group dev xenon --max-absolute B strands_code_cli/platform_io.py strands_code_cli/dispatch/attachments.py strands_code_cli/memory/memory_file.py tests/test_platform_io.py tests/ui/test_attachments.py tests/memory/test_memory_curate.py` | ✅ green |
| 24-02-T2 | 24-02 | 2 | SEC-01, SEC-02, SEC-03, SEC-04 | D-01..D-04 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q && uv run pytest tests/rig/ -q && uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports && uv lock --check && test -z "$(git diff ee42ea2 -- strands_code_agent/)"` | ✅ green |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Nyquist Audit Results (`sys.monitoring`)

Measured with `sys.monitoring.events.LINE` against `tests/` (`2204 passed, 20 deselected`) with zero runtime edits (`tests/policy/test_policy.py` and `tests/memory/test_memory_curate.py` closed the 3 uncovered reachable Phase 24 branches: `env --split-string "..."`, bare `env -S` / `env -iS`, and `_is_scan_forbidden` key-shaped files):

| Module | Covered / Total Stmts | Coverage | Phase 24 Coverage / Note |
|---|---|---|---|
| `strands_code_cli/policy/scope.py` | `58 / 58` | `100.0%` | `100.0%` (`default_roots`, `effective_roots`, `_rule_base_dir`) |
| `strands_code_cli/policy/core.py` | `624 / 665` | `93.8%` | `100.0%` of Phase 24 hunks (`git fetch`, `env -S` / `exec -a` / POSIX assignment unwrap, file tool scope); closed lines `744`, `753` |
| `strands_code_cli/policy/codeact.py` | `223 / 224` | `99.6%` | `100.0%` of Phase 24 hunks (only pre-existing line `213` missed) |
| `strands_code_cli/platform_io.py` | `103 / 103` | `100.0%` | `100.0%` (`_root_stop_set`, `hit_stop` in `refuse_symlink_under_roots`) |
| `strands_code_cli/dispatch/attachments.py` | `281 / 287` | `97.9%` | `100.0%` of reachable Phase 24 hunks (`_walk_root_pairs`, `_initial_symlink_walk_cursor`, `not isinstance(..., Allow)`); line `345` is an unreachable POSIX `Path.parts` `("", ".")` guard |
| `strands_code_cli/memory/memory_file.py` | `368 / 450` | `81.8%` | `100.0%` of Phase 24 `_is_scan_forbidden` / `_ScanReader` symlink guard; closed line `408` (key-shaped skip) |
| **Total (`6` Phase 24 modules)** | **`1,657 / 1,787`** | **`92.7%`** | **Zero runtime edits required during `/gsd-validate-phase 24`** |

---

## Validation Sign-Off

- [x] All tasks have `<automated>` verify entries wired across Waves 1–2
- [x] `D-24` (`strands_code_agent/` untouched) and restricted-module invariants preserved
- [x] All 5 `import-linter` contracts passing (`lint-imports`)
- [x] Repo-wide `xenon --max-absolute B strands_code_cli tests scripts` green (`CC <= 10`)
- [x] `nyquist_compliant: true` updated upon Wave 2 completion and re-verified on `2026-11-29`

**Approval:** validated 2026-11-29 (`2204` passed, `20` deselected, `53` rig tests passed, `0` runtime edits, all static CI gates green)
