---
phase: 27
slug: routing-setup-same-model-effort-provider-endpoints
status: validated
nyquist_compliant: true
wave_0_complete: true
created: 2026-12-01
updated: 2026-12-01
head: 8d6a45a
---

# Phase 27 — Validation Strategy & Nyquist Audit

> Finalized Nyquist validation contract for Waves 1–2, pre-UAT fix (`d63fdab`), and Nyquist gap-fill (`ROUTE-04`, `ROUTE-05`, `MODEL-10`).

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | `pytest` (`9.2.0`+ in `.venv`), `import-linter>=2.17`, `radon` / `xenon`, `ruff>=0.17.1` |
| **Config file** | `pyproject.toml` (`[tool.pytest.ini_options]`, `[tool.ruff]`, `[tool.importlinter]`) |
| **Quick run command** | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/routing/ tests/dispatch/test_router_setup.py tests/dispatch/test_cli_entry.py tests/model/ tests/entry/test_first_run.py tests/entry/test_subagent.py tests/loop/test_loop_routing.py tests/loop/test_btw.py tests/cost/test_cost_context.py -q` |
| **Full suite command** | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q && HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/rig/ tests/cost/test_cost_context.py -q` |
| **Static gates command** | `uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports && uv lock --check && test -z "$(git diff ee42ea2 -- strands_code_agent/)"` |
| **Final Audit Runtime** | ~20.4s (`551 passed`), ~70.0s (full `2324 passed` + `153 passed` rig/hygiene) |

---

## Sampling Rate

- **After every task commit:** Targeted `pytest` suite + `ruff check`, `xenon --max-absolute B`, and `lint-imports`.
- **After Wave 1 (`27-01`, `27-02`):** `895 passed, 6 deselected` across combined Wave 1 suites + restricted-module hygiene + static gates.
- **After Wave 2 (`27-03`) & Post-UAT/Nyquist Audit (`d63fdab` + 7 new edge-case tests):** `2324 passed, 20 deselected` (`tests/`), `153 passed` (`tests/rig/` + `tests/cost/test_cost_context.py`), `All checks passed!`, `186 files already formatted`, `xenon CC <= 10`, `lint-imports` (`5 kept, 0 broken`), `uv lock --check` (`Resolved 143 packages`), and `git diff ee42ea2 -- strands_code_agent/` empty (`D-24`).

---

## Per-Task Verification Map

| Task ID | Plan / Commit | Wave | Requirement | Decision Ref | Automated Command | Status |
|---|---|---|---|---|---|---|
| 27-01-T1 | `27-01` (`ed377dc`) | 1 | MODEL-10 | D-04 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/model/test_model_switch.py tests/dispatch/test_cli_entry.py tests/entry/test_subagent.py -q && uv run --group dev ruff check strands_code_cli/model strands_code_cli/dispatch/model_picker.py strands_code_cli/entry/main.py strands_code_cli/loop/subagent.py && uv run --group dev xenon --max-absolute B strands_code_cli/model strands_code_cli/dispatch/model_picker.py strands_code_cli/entry/main.py strands_code_cli/loop/subagent.py && uv run --group dev lint-imports` | ✅ green (`255 passed`) |
| 27-01-T2 | `27-01` (`ed377dc`) | 1 | MODEL-10 | D-04, D-05 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/model/ tests/entry/ tests/dispatch/test_cli_entry.py tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports && test -z "$(git diff ee42ea2 -- strands_code_agent/)"` | ✅ green (`455 passed`) |
| 27-02-T1 | `27-02` (`392df7b`) | 1 | ROUTE-05 | D-02, D-03 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/dispatch/test_router_setup.py tests/routing/test_routing_strategy.py tests/routing/test_routing.py -q && uv run --group dev ruff check strands_code_cli/model/provider_id.py strands_code_cli/routing strands_code_cli/dispatch/route_setup.py && uv run --group dev xenon --max-absolute B strands_code_cli/model/provider_id.py strands_code_cli/routing strands_code_cli/dispatch/route_setup.py && uv run --group dev lint-imports` | ✅ green |
| 27-02-T2 | `27-02` (`392df7b`) | 1 | ROUTE-05 | D-02, D-03 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/dispatch/test_router_setup.py tests/routing/ tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports` | ✅ green (`512 passed`) |
| 27-03-T1 | `27-03` (`c11451d`) | 2 | ROUTE-04, MODEL-10 | D-01, D-04 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/routing/test_routing.py tests/loop/test_loop_routing.py tests/loop/test_btw.py tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli/routing/core.py strands_code_cli/loop/routing_hook.py strands_code_cli/loop/core.py && uv run --group dev xenon --max-absolute B strands_code_cli/routing/core.py strands_code_cli/loop/routing_hook.py strands_code_cli/loop/core.py && uv run --group dev lint-imports` | ✅ green |
| 27-03-T2 | `27-03` (`c11451d`) | 2 | ROUTE-04, MODEL-10 | D-01..D-05 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q && HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/rig/ tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports && uv lock --check && test -z "$(git diff ee42ea2 -- strands_code_agent/)"` | ✅ green (`2316 passed`) |
| 27-UAT-fix | Pre-UAT (`d63fdab`) | UAT | ROUTE-05 | D-02 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/routing/ tests/dispatch/test_router_setup.py tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports` | ✅ green (`516 passed`) |
| 27-NYQUIST | Audit (`gsd-nyquist-auditor`) | Audit | ROUTE-04, ROUTE-05, MODEL-10 | D-01..D-05 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q && HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/rig/ tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports && uv lock --check && test -z "$(git diff ee42ea2 -- strands_code_agent/)"` | ✅ green (`2324 passed` + `153 passed`) |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Wave 0 Requirements

Existing infrastructure covers all static, unit, rig, and restricted-module hygiene test tooling (`uv sync --locked --all-extras --group dev`).

---

## Nyquist Audit Gap-Fill Summary

7 additional edge-case test methods were added across 4 test files (`strands_code_cli/` and `strands_code_agent/` untouched):
- `tests/model/test_model_switch.py`: `test_litellm_gateway_api_key_whitespace_and_secondary_fallback`, `test_effective_api_mode_for_rejects_malformed_url_and_non_openai`, `test_meta_custom_base_url_and_anthropic_discovery_with_env_url` (`L6465-6563`)
- `tests/routing/test_routing.py`: `test_single_candidate_keyless_openrouter_preserves_prior_native_503_detail`, `test_single_engine_openrouter_keyless_reports_openrouter_failed` (`L3317-3377`)
- `tests/loop/test_loop_routing.py`: `test_failed_model_switch_preserves_active_effort` (`L2287-2328`)
- `tests/loop/test_btw.py`: `test_btw_same_model_unsupported_effort_holds_to_live_model` (`L2438-2500`)

---

## Validation Sign-Off

- [x] All tasks have `<automated>` verify commands
- [x] Sampling continuity: no 3 consecutive tasks without automated verification
- [x] `27-01`, `27-02`, `27-03`, `d63fdab`, and Nyquist gap-fill tests executed and all `2,324` default tests + `153` rig/hygiene tests pass after final edit
- [x] `ruff check`, `ruff format --check`, `xenon --max-absolute B`, `lint-imports` (`5/5`), `uv lock --check`, and `D-24` green
- [x] **Approval:** ✅ validated (Nyquist COMPLIANT)
