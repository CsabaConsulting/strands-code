---
phase: 23
slug: v2-0-structural-review-hygiene
status: validated
nyquist_compliant: true
wave_0_complete: true
created: 2026-11-28
updated: 2026-11-28
---

# Phase 23 — Validation Strategy

> Per-phase Nyquist validation contract for Waves 1–6 (`STRUCT-02`, `CLEANUP-02`).

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | `pytest` (`9.2.0`+ in `.venv`), `import-linter>=2.15`, `radon` / `xenon`, `ruff>=0.17.1` |
| **Config file** | `pyproject.toml` (`[tool.pytest.ini_options]`, `[tool.ruff]`, `[tool.importlinter]`) |
| **Quick run command** | `uv run --group dev lint-imports && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts` |
| **Full suite command** | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q` |
| **Static gates command** | `uv run ruff check strands_code_cli tests scripts && uv run ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports && uv lock --check` |
| **Estimated runtime** | ~5 seconds (`lint-imports` + `xenon`), ~82 seconds (full `tests/ -q` + gates) |

---

## Sampling Rate

- **After every task commit:** Run targeted `pytest`, `uv run --group dev lint-imports`, `uv run ruff check`, and scoped `xenon --max-absolute B` for modified layers.
- **After every plan wave:** Run `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q`, `uv run --group dev lint-imports`, and verify `git diff ee42ea2 -- strands_code_agent/` is empty (`D-24`).
- **After Wave 6 completion:** Run full pytest + `tests/rig/` + `tests/evals/` + `scripts/evals/driver.py --offline` + all 6 CI gates (`--max-absolute B`).

---

## Per-Task Verification Map

| Task ID | Plan | Wave | Requirement | Decision Ref | Automated Command | Status |
|---------|------|------|-------------|--------------|-------------------|--------|
| 23-01-T1 | 23-01 | 1 | STRUCT-02, CLEANUP-02 | D-01, D-09 | `uv run python -c "import strands_code_cli.platform_io, strands_code_cli.ui.stdin_guard, strands_code_cli.model.provider_config, strands_code_cli.model.credentials"` | ✅ green |
| 23-01-T2 | 23-01 | 1 | STRUCT-02 | D-01, D-07 | `uv run --group dev lint-imports && HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q && uv run ruff check strands_code_cli tests scripts` | ✅ green |
| 23-02-T1 | 23-02 | 2 | STRUCT-02, CLEANUP-02 | D-02, D-03, D-04, D-05, D-09 | `uv run --group dev xenon --max-absolute B strands_code_cli/model strands_code_cli/cost strands_code_cli/ui strands_code_cli/session strands_code_cli/platform_io.py && uv run --group dev lint-imports` | ✅ green |
| 23-02-T2 | 23-02 | 2 | STRUCT-02, CLEANUP-02 | D-02, D-03, D-09 | `uv run --group dev xenon --max-absolute B strands_code_cli/model strands_code_cli/memory strands_code_cli/policy strands_code_cli/cost strands_code_cli/ui strands_code_cli/session strands_code_cli/platform_io.py && HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q` | ✅ green |
| 23-03-T1 | 23-03 | 3 | STRUCT-02, CLEANUP-02 | D-02, D-03, D-05, D-09 | `uv run --group dev xenon --max-absolute B strands_code_cli/routing && uv run --group dev lint-imports && HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/routing/ -q` | ✅ green |
| 23-03-T2 | 23-03 | 3 | STRUCT-02, CLEANUP-02 | D-02, D-03, D-09 | `uv run --group dev xenon --max-absolute B strands_code_cli/routing strands_code_cli/sandbox && uv run --group dev lint-imports && HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q` | ✅ green |
| 23-04-T1 | 23-04 | 4 | STRUCT-02, CLEANUP-02 | D-02, D-03, D-09 | `uv run --group dev xenon --max-absolute B strands_code_cli/dispatch && uv run --group dev lint-imports && HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/dispatch/ -q` | ✅ green |
| 23-04-T2 | 23-04 | 4 | STRUCT-02, CLEANUP-02 | D-02, D-03, D-04, D-05, D-07 | `uv run --group dev xenon --max-absolute B strands_code_cli && uv run --group dev lint-imports && HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q` | ✅ green |
| 23-05-T1 | 23-05 | 5 | STRUCT-02, CLEANUP-02 | D-03, D-09 | `uv run --group dev xenon --max-absolute B scripts && uv run ruff check scripts && uv run pytest tests/evals/ -q` | ✅ green |
| 23-05-T2 | 23-05 | 5 | STRUCT-02 | D-03, D-07 | `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports && uv run ruff check strands_code_cli tests scripts && HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q` | ✅ green |
| 23-06-T1 | 23-06 | 6 | CLEANUP-02 | D-06 | `grep -rn "xenon --max-absolute C\|entry\.provider_config\|ui\.attachments\|entry\.subagent\|Bedrock_SETUP_POINTER" README.md AGENTS.md GEMINI.md .planning/INVARIANTS.md || echo CLEAN` | ✅ green |
| 23-06-T2 | 23-06 | 6 | STRUCT-02, CLEANUP-02 | D-06, D-07 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q && uv run pytest tests/rig/ -q && uv run pytest tests/evals/ -q && uv run python scripts/evals/driver.py --offline && uv run ruff check strands_code_cli tests scripts && uv run ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports && uv lock --check && test -z "$(git diff ee42ea2 -- strands_code_agent/)"` | ✅ green |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Validation Sign-Off

- [x] All tasks have `<automated>` verify entries wired across Waves 1–6
- [x] `D-24` (`strands_code_agent/` untouched) and restricted-module invariants preserved
- [x] All 5 `import-linter` contracts passing (`lint-imports`)
- [x] Repo-wide `xenon --max-absolute B strands_code_cli tests scripts` green (`CC <= 10`)
- [x] `nyquist_compliant: true` updated during Wave 6 completion (`2026-11-28`)
