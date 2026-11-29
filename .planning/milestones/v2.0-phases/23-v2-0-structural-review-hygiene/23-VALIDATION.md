---
phase: 23
slug: v2-0-structural-review-hygiene
status: validated
nyquist_compliant: true
wave_0_complete: true
created: 2026-11-28
updated: 2026-11-28
validated: 2026-11-28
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
- **After `/gsd-verify-work 23` & `/gsd-secure-phase 23`:** Re-audited `sys.monitoring` statement coverage (`7,323/7,739 = 94.6%` across all `39` Phase 23 refactored/split modules; `100.0%` across all `8` newly-authored Phase 23 structural leaves/entry/shims), full test suite (`2189 passed, 20 deselected`), and all 6 CI gates with zero runtime edits.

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

## Nyquist Audit Results (`sys.monitoring`)

Measured with `sys.monitoring.events.LINE` against `tests/` (`2189 passed, 20 deselected`) with zero runtime edits:

### Newly-Authored Phase 23 Structural Modules (`100.0%`)

| Module | Covered / Total Stmts | Coverage | Note |
|---|---|---|---|
| `strands_code_cli/__init__.py` | `8 / 8` | `100.0%` | Lazy `main` `__getattr__` + `AttributeError` + `disable_cwd_dotenv()` |
| `strands_code_cli/platform_io.py` | `125 / 125` | `100.0%` | Closed missing-`dotenv` branch (`225-226`) in `tests/test_platform_io.py` |
| `strands_code_cli/sandbox/monty.py` | `2 / 2` | `100.0%` | Thin downward re-export shim verified against `policy.monty` |
| `strands_code_cli/ui/stdin_guard.py` | `26 / 26` | `100.0%` | Layer-7 extracted leaf |
| `strands_code_cli/ui/output.py` | `18 / 18` | `100.0%` | Consolidated `prompt_inline` + `print_plain` |
| `strands_code_cli/model/provider_id.py` | `13 / 13` | `100.0%` | Canonical `provider_of()` leaf |
| `strands_code_cli/model/credentials.py` | `51 / 51` | `100.0%` | Extracted credential-presence predicates |
| `strands_code_cli/sandbox/cli.py` | `45 / 45` | `100.0%` | Extracted `box_app` Typer CLI wiring |

### Split & Refactored Submodules Summary (`31` modules)

| Package Group | Covered / Total Stmts | Coverage | Scope |
|---|---|---|---|
| `model/` (`provider_config`, `model_switch`, `history`, `discovery`, `resolve`) | `1,029 / 1,070` | `96.2%` | Live discovery SDK error/ImportError fallbacks & defensive branches |
| `memory/` (`marketplace`, `_github`, `_archive`, `_catalog`, `_lock`) | `1,122 / 1,176` | `95.4%` | Defensive archive/catalog edge paths |
| `routing/` (`core`, `strategy`, `validate`, `questions`) | `986 / 1,047` | `94.2%` | Remaining CLI warning/fallback branches |
| `sandbox/` (`box`, `providers`, `render`, `doctor`) | `699 / 711` | `98.3%` | Host binary/AppArmor environment branches |
| `policy/monty.py` | `275 / 278` | `98.9%` | Moved Monty VM core |
| `dispatch/` (`core`, `route_setup`, `model_picker`, `skills_cmd`, `memory_cmd`, `session_cmd`) | `1,512 / 1,632` | `92.6%` | Interactive TTY prompt fallback branches |
| `loop/` (`core`, `history`, `routing_hook`, `memory_review`, `metrics`, `subagent`) | `1,360 / 1,461` | `93.1%` | Interactive loop/signal/edge fallback branches |
| **Total (`39` Phase 23 modules)** | **`7,323 / 7,739`** | **`94.6%`** | **Zero runtime edits required during `/gsd-validate-phase 23`** |

---

## Validation Sign-Off

- [x] All tasks have `<automated>` verify entries wired across Waves 1–6
- [x] `D-24` (`strands_code_agent/` untouched) and restricted-module invariants preserved
- [x] All 5 `import-linter` contracts passing (`lint-imports`)
- [x] Repo-wide `xenon --max-absolute B strands_code_cli tests scripts` green (`CC <= 10`)
- [x] `nyquist_compliant: true` updated during Wave 6 completion and re-verified on `2026-11-28`

**Approval:** validated 2026-11-28 (`2189` passed, `20` deselected, `0` runtime edits, `6/6` CI gates green)
