---
phase: 29
slug: smart-routing-economics-escalation-1-rtt-decisions
status: validated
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
| 29-01-T1 | 29-01 | 1 | ROUTE-08 | D-01, D-02 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/routing/test_routing_strategy.py tests/routing/test_routing.py tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli/routing/strategy.py strands_code_cli/routing/validate.py strands_code_cli/routing/questions.py strands_code_cli/routing/core.py && uv run --group dev xenon --max-absolute B strands_code_cli/routing/strategy.py strands_code_cli/routing/validate.py strands_code_cli/routing/questions.py strands_code_cli/routing/core.py && uv run --group dev lint-imports` | ✅ green |
| 29-01-T2 | 29-01 | 1 | ROUTE-08, ROUTE-09 | D-01, D-02, D-03 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/routing/test_routing.py tests/loop/test_loop_routing.py tests/loop/test_btw.py tests/loop/test_loop_cancel.py tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli/routing/questions.py strands_code_cli/routing/core.py strands_code_cli/loop/routing_hook.py strands_code_cli/loop/core.py && uv run --group dev xenon --max-absolute B strands_code_cli/routing/questions.py strands_code_cli/routing/core.py strands_code_cli/loop/routing_hook.py strands_code_cli/loop/core.py && uv run --group dev lint-imports` | ✅ green |
| 29-01-T3 | 29-01 | 1 | ROUTE-08, ROUTE-09 | D-01..D-03 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/routing/test_routing_strategy.py tests/routing/test_routing.py tests/loop/test_loop_routing.py tests/loop/test_btw.py tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports` | ✅ green |
| 29-02-T1 | 29-02 | 1 | ROUTE-10 | D-04, D-05 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/routing/test_routing_transports.py tests/routing/test_routing.py -q && uv run --group dev ruff check strands_code_cli/routing/transports.py && uv run --group dev xenon --max-absolute B strands_code_cli/routing/transports.py && uv run --group dev lint-imports` | ✅ green |
| 29-02-T2 | 29-02 | 1 | ROUTE-10 | D-04, D-05 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/routing/test_routing_transports.py -q && uv run --group dev ruff check strands_code_cli/routing/transports.py tests/routing/test_routing_transports.py && uv run --group dev ruff format --check strands_code_cli/routing/transports.py tests/routing/test_routing_transports.py && uv run --group dev xenon --max-absolute B strands_code_cli/routing/transports.py tests/routing/test_routing_transports.py && uv run --group dev lint-imports` | ✅ green |
| 29-03-T1 | 29-03 | 2 | ROUTE-10 | D-04, D-05 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/routing/test_routing_transports.py tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli/routing/questions.py strands_code_cli/routing/core.py && uv run --group dev xenon --max-absolute B strands_code_cli/routing/questions.py strands_code_cli/routing/core.py && uv run --group dev lint-imports` | ✅ green |
| 29-03-T2 | 29-03 | 2 | ROUTE-10 | D-04, D-05 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/routing/ tests/loop/ tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports` | ✅ green |
| 29-03-T3 | 29-03 | 2 | ROUTE-08, ROUTE-09, ROUTE-10 | D-01..D-05 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q && HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/rig/ tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports && uv lock --check && test -z "$(git diff ee42ea2 -- strands_code_agent/)"` | ✅ green |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Wave 0 Requirements

Existing infrastructure covers all static, unit, rig, and restricted-module hygiene test tooling (`uv sync --locked --all-extras --group dev`).

---

## Validation Sign-Off

- [x] All tasks have `<automated>` verify commands
- [x] Sampling continuity: no 3 consecutive tasks without automated verification
- [x] `29-01`, `29-02`, and `29-03` executed and all regression tests pass after final edit
- [x] `ruff check`, `ruff format --check`, `xenon --max-absolute B`, `lint-imports` (`5/5`), `uv lock --check`, and `D-24` green
- [x] **Approval:** ✅ approved

---

## Audit Log

**Audited:** `2026-12-02T07:23:00Z` on `HEAD` (`952d34c`, including UAT fix `b580381`)

### Coverage Audit & Gaps Filled

Inspected every modified production branch across `routing/{strategy,validate,questions,transports,core}.py` and `loop/{routing_hook,core}.py` for `ROUTE-08`, `ROUTE-09`, `ROUTE-10`, and `D-01`..`D-05`, and added 10 focused behavioral tests (zero production files modified):

1. `tests/routing/test_routing.py` (`TestPhase29NyquistEdgeCoverage` — 8 tests):
   - `test_is_warm_prefix_cache_exact_zero_and_non_finite_rejected`: `elapsed == 0.0` (`True`), `NaN`, `+Inf`, `-Inf` (`False`).
   - `test_route_cost_delta_warm_unpriced_returns_na`: warm history `route_cost_delta()` returns `"n/a"` when unpriced.
   - `test_saar_3rd_place_tie_and_switch_margin_holds_when_current_is_top`: 3rd-place warm `current_model` within `tie_margin` wins via warm cache read (`_saar_challengers`), and `warm_active and switch_margin > 0.0 and top == current_model` refuses to tie-break away to a cheaper challenger (`_saar_tie_winner`).
   - `test_gate_model_confidence_threshold_precedes_switch_margin`: `top_prob < confidence_threshold` holds `None` rather than bypassing via `switch_margin`.
   - `test_build_decision_state_empty_prev_effort_and_single_candidate_signals`: `prev_effort=""` normalizes to `None`, and `_decide_single_candidate()` forwards `signals` (`prev_*`) into `build_decision_state()`.
   - `test_snap_unranked_only_and_custom_only_union_omits_pick_effort`: `snap_effort_choice("medium", ["auto"]) is None` and custom-only candidate union returns `[]`.
   - `test_1rtt_llm_uncertain_call2_valid_and_unsupported_safe_default_holds`: `llm` 1-RTT `pick_effort=Uncertain` -> Call 2 valid choice routes without fallback; double-`Uncertain` when all candidate levels fail `validate_routed_effort()` holds (`_safe_default_effort()` returns `None`).
   - `test_1rtt_calibrated_uncertain_effort_calls_2_and_holds_and_single_level_pick`: calibrated `openrouter` 1-RTT `pick_effort=Uncertain` runs Call 2 and holds (`"openrouter uncertain"`) without invoking `_safe_default_effort()`; multi-candidate Call 1 picking a 1-level candidate (`NOVA_MICRO` `"off"`) completes in 1 RTT.
2. `tests/routing/test_routing_transports.py` (`TestPhase29PerQuestionUnlistedAndUncertain` — 1 test):
   - `test_bytes_allow_unlisted_fails_closed_and_empty_uncertain_reason_defaults`: `allow_unlisted_choices=b"pick_effort"` fails closed (`StructuredOutputException` / `False`) and empty `Uncertain("")` defaults to `error == "uncertain"`.
3. `tests/loop/test_loop_routing.py` (`TestPhase29TurnOutcomeAndWarmRouting` — 1 test):
   - `test_failed_model_switch_and_compact_leave_turn_outcome_untouched`: failed `/model` (`resolved_id=None`) and `/compact` leave `st["turn_outcome"]` unchanged.

### Observed Post-Edit Verification Results

- **Phase 29 targeted suite:** `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/routing/ tests/loop/test_loop_routing.py tests/loop/test_btw.py tests/cost/test_cost_context.py -q` -> `686 passed, 7 deselected, 2 warnings in 17.96s`
- **Full repository suite:** `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q` -> `2403 passed, 20 deselected, 1129 warnings in 67.63s`
- **Rig & restricted-module hygiene:** `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/rig/ tests/cost/test_cost_context.py -q` -> `154 passed, 2 warnings in 8.94s`
- **Ruff lint & format:** `uv run --group dev ruff check strands_code_cli tests scripts` -> `All checks passed!`; `uv run --group dev ruff format --check strands_code_cli tests scripts` -> `186 files already formatted`
- **Cyclomatic complexity:** `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts` -> exited `0` (`CC <= 10`)
- **Architecture contracts:** `uv run --group dev lint-imports` -> `Analyzed 77 files, 312 dependencies. Contracts: 5 kept, 0 broken.`
- **Lockfile & upstream boundary (`D-24`):** `uv lock --check` -> `Resolved 143 packages in 2ms`; `test -z "$(git diff ee42ea2 -- strands_code_agent/)"` -> exited `0` (empty diff)
