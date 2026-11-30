---
phase: 24
slug: policy-security-symlink-hardening
status: draft
nyquist_compliant: false
wave_0_complete: true
created: 2026-11-29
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

---

## Per-Task Verification Map

| Task ID | Plan | Wave | Requirement | Decision Ref | Automated Command | Status |
|---------|------|------|-------------|--------------|-------------------|--------|
| 24-01-T1 | 24-01 | 1 | SEC-01 | D-01 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/policy/test_policy.py tests/policy/test_tool_surface.py tests/policy/test_diff_gate.py -q && uv run --group dev xenon --max-absolute B strands_code_cli/policy/scope.py strands_code_cli/policy/core.py` | ⬜ pending |
| 24-01-T2 | 24-01 | 1 | SEC-02 | D-02 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/policy/test_policy.py -q && uv run --group dev xenon --max-absolute B strands_code_cli/policy/core.py` | ⬜ pending |
| 24-01-T3 | 24-01 | 1 | SEC-03 | D-03 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/policy/ -q && uv run --group dev ruff check strands_code_cli/policy tests/policy && uv run --group dev ruff format --check strands_code_cli/policy tests/policy && uv run --group dev xenon --max-absolute B strands_code_cli/policy tests/policy && uv run --group dev lint-imports` | ⬜ pending |
| 24-02-T1 | 24-02 | 2 | SEC-04 | D-04 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/test_platform_io.py tests/ui/test_attachments.py tests/memory/test_memory_curate.py tests/memory/test_memory_file.py -q && uv run --group dev xenon --max-absolute B strands_code_cli/platform_io.py strands_code_cli/dispatch/attachments.py strands_code_cli/memory/memory_file.py tests/test_platform_io.py tests/ui/test_attachments.py tests/memory/test_memory_curate.py` | ⬜ pending |
| 24-02-T2 | 24-02 | 2 | SEC-01, SEC-02, SEC-03, SEC-04 | D-01..D-04 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q && uv run pytest tests/rig/ -q && uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports && uv lock --check && test -z "$(git diff ee42ea2 -- strands_code_agent/)"` | ⬜ pending |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Validation Sign-Off

- [ ] All tasks have `<automated>` verify entries wired across Waves 1–2
- [ ] `D-24` (`strands_code_agent/` untouched) and restricted-module invariants preserved
- [ ] All 5 `import-linter` contracts passing (`lint-imports`)
- [ ] Repo-wide `xenon --max-absolute B strands_code_cli tests scripts` green (`CC <= 10`)
- [ ] `nyquist_compliant: true` updated upon Wave 2 completion and verification
