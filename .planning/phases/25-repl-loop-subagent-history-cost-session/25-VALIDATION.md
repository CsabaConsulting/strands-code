---
phase: 25
slug: repl-loop-subagent-history-cost-session
status: validated
nyquist_compliant: true
wave_0_complete: true
created: 2026-11-30
updated: 2026-11-30
validated: 2026-11-30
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
- **After `/gsd-verify-work 25` & `/gsd-secure-phase 25`:** Re-audited `sys.monitoring` statement coverage (`3,047/3,211 = 94.9%` across all `11` Phase 25 modified modules; `513/534 = 96.1%` across Phase 25 changed lines, `100.0%` of newly-authored POSIX-reachable Phase 25 lines), full test suite (`2255 passed, 20 deselected` + `53 passed` rig tests), and all static CI gates with zero runtime edits.

---

## Per-Task Verification Map

| Task ID | Plan | Wave | Requirement | Decision Ref | Automated Command | Status |
|---------|------|------|-------------|--------------|-------------------|--------|
| 25-01-T1 | 25-01 | 1 | COST-03 | D-03 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/cost/test_cost_context.py -q && uv run --group dev xenon --max-absolute B strands_code_cli/cost/cost_context.py tests/cost/test_cost_context.py` | ✅ green |
| 25-01-T2 | 25-01 | 1 | COST-03 | D-03 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/cost/ -q && uv run --group dev xenon --max-absolute B strands_code_cli/cost/live_pricing.py strands_code_cli/cost/cost_context.py tests/cost/test_live_pricing.py tests/cost/test_cost_context.py` | ✅ green |
| 25-01-T3 | 25-01 | 1 | SESS-02 | D-05 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/session/test_session_index.py tests/cost/ -q && uv run ruff check strands_code_cli/cost strands_code_cli/session tests/cost tests/session && uv run ruff format --check strands_code_cli/cost strands_code_cli/session tests/cost tests/session && uv run --group dev xenon --max-absolute B strands_code_cli/cost strands_code_cli/session tests/cost tests/session && uv run --group dev lint-imports` | ✅ green |
| 25-02-T1 | 25-02 | 1 | HIST-01 | D-04 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/model/test_model_switch.py -q && uv run --group dev xenon --max-absolute B strands_code_cli/model/history.py tests/model/test_model_switch.py` | ✅ green |
| 25-02-T2 | 25-02 | 1 | HIST-01 | D-04 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/loop/test_btw.py tests/model/test_model_switch.py -q && uv run ruff check strands_code_cli/model/history.py strands_code_cli/loop/btw.py tests/model/test_model_switch.py tests/loop/test_btw.py && uv run ruff format --check strands_code_cli/model/history.py strands_code_cli/loop/btw.py tests/model/test_model_switch.py tests/loop/test_btw.py && uv run --group dev xenon --max-absolute B strands_code_cli/model/history.py strands_code_cli/loop/btw.py tests/model/test_model_switch.py tests/loop/test_btw.py && uv run --group dev lint-imports` | ✅ green |
| 25-03-T1 | 25-03 | 2 | LOOP-07 | D-01 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/entry/test_subagent.py tests/policy/test_policy_gate.py tests/loop/test_loop_cancel.py -q && uv run --group dev xenon --max-absolute B strands_code_cli/loop/subagent.py strands_code_cli/policy/policy_gate.py strands_code_cli/loop/core.py tests/entry/test_subagent.py tests/policy/test_policy_gate.py tests/loop/test_loop_cancel.py` | ✅ green |
| 25-03-T2 | 25-03 | 2 | LOOP-07 | D-01 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/loop/test_btw.py tests/loop/test_loop_cancel.py tests/loop/test_plan_cancel.py -q && uv run --group dev xenon --max-absolute B strands_code_cli/loop/pump.py strands_code_cli/loop/core.py tests/loop/test_btw.py tests/loop/test_loop_cancel.py tests/loop/test_plan_cancel.py && uv run --group dev lint-imports` | ✅ green |
| 25-03-T3 | 25-03 | 2 | LOOP-08 | D-02 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/memory/test_memory_curate.py tests/loop/test_plan_cancel.py -q && uv run --group dev xenon --max-absolute B strands_code_cli/memory/memory_modes.py strands_code_cli/loop/memory_review.py strands_code_cli/loop/core.py tests/memory/test_memory_curate.py tests/loop/test_plan_cancel.py` | ✅ green |
| 25-03-T4 | 25-03 | 2 | LOOP-07, LOOP-08, COST-03, HIST-01, SESS-02 | D-01..D-05 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q && HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/rig/ -q && uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports && uv lock --check && test -z "$(git diff ee42ea2 -- strands_code_agent/)"` | ✅ green |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Nyquist Audit Results (`sys.monitoring`)

Measured with `sys.monitoring.events.LINE` against `tests/` (`2255 passed, 20 deselected`) with zero runtime edits (added targeted Nyquist regression tests across 7 test files closing `_tool_result_chars` string/non-dict/raw items, `_bedrock_table_rows`/`_openrouter_table_rows`, `_parse_openrouter_entry`/`openrouter_entry` miss, `SessionIndex.forget`/`set_model` edges, `canonical_prefix_hash` string `toolResult`, `subagent` cancel-tag fallback & non-Mapping `_track_resumed_child`, `_boundary_revise_seed`/`resolve_revised`, `_consume_discarded_btw`, `_reset_btw_on_clear(None)`, and `_handle_turn_attempt_exception`):

| Module | Covered / Total Stmts | Coverage | Phase 25 Changed Stmts | Note |
|---|---|---|---|---|
| `strands_code_cli/cost/cost_context.py` | `496 / 504` | `98.4%` | `59 / 59` (`100.0%`) | `100.0%` of Phase 25 hunks |
| `strands_code_cli/cost/live_pricing.py` | `369 / 412` | `89.6%` | `86 / 87` | Line `176` is multi-line `if (` AST opener in `_valid_pos_window`; body `177–183` is `100.0%` covered |
| `strands_code_cli/session/session_index.py` | `137 / 141` | `97.2%` | `76 / 78` | Only non-POSIX `fcntl = None` fallback (`22`) & `os.chmod` (`125`) missed on Linux |
| `strands_code_cli/model/history.py` | `174 / 183` | `95.1%` | `47 / 48` | Line `286` is multi-line `if (` AST opener in `_append_or_merge_converted`; body `287–294` is `100.0%` covered |
| `strands_code_cli/loop/btw.py` | `226 / 226` | `100.0%` | `23 / 23` (`100.0%`) | Full module `100.0%` |
| `strands_code_cli/loop/subagent.py` | `171 / 172` | `99.4%` | `51 / 51` (`100.0%`) | `100.0%` of Phase 25 hunks |
| `strands_code_cli/policy/policy_gate.py` | `463 / 467` | `99.1%` | `14 / 14` (`100.0%`) | `100.0%` of Phase 25 hunks |
| `strands_code_cli/loop/pump.py` | `236 / 269` | `87.7%` | `65 / 78` | Newly-authored `flush_btw_history`, `_consume_discarded_btw`, `_handle_single_worker_interrupt` `100.0%` covered; shifted pre-existing pump lines (`589`, `615–627`, `681`) only |
| `strands_code_cli/loop/memory_review.py` | `167 / 191` | `87.4%` | `35 / 35` (`100.0%`) | `100.0%` of Phase 25 hunks |
| `strands_code_cli/memory/memory_modes.py` | `123 / 125` | `98.4%` | `8 / 8` (`100.0%`) | `100.0%` of Phase 25 hunks |
| `strands_code_cli/loop/core.py` | `485 / 521` | `93.1%` | `49 / 53` | Only moved pre-existing `_invoke_single_worker` cancel lines (`237`, `239–241`) missed |
| **Total (`11` Phase 25 modules)** | **`3,047 / 3,211`** | **`94.9%`** | **`513 / 534` (`96.1%`)** | **Zero runtime edits required during `/gsd-validate-phase 25`** |

---

## Wave 0 Requirements

Existing infrastructure covers all Phase 25 test files (`tests/cost/`, `tests/session/`, `tests/model/`, `tests/loop/`, `tests/entry/`, `tests/policy/`, `tests/memory/`) with zero new packages or test frameworks needed.

---

## Validation Sign-Off

- [x] All tasks have `<automated>` verify entries wired across Waves 1–2
- [x] Wave 1 (`25-01`, `25-02`) files are strictly disjoint for parallel execution
- [x] `D-24` (`strands_code_agent/` untouched) and restricted-module invariants (`tests/cost/test_cost_context.py`) preserved
- [x] All 5 `import-linter` contracts (`lint-imports`) and `xenon --max-absolute B` (`CC <= 10`) wired per wave
- [x] `nyquist_compliant: true` updated upon Wave 2 completion and re-verified on `2026-11-30`

**Approval:** validated 2026-11-30 (`2255` passed, `20` deselected, `53` rig tests passed, `0` runtime edits, all static CI gates green)
