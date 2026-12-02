---
phase: 27-routing-setup-same-model-effort-provider-endpoints
status: PASSED
verified: 2026-12-01
plans_verified:
  - 27-01-PLAN.md
  - 27-02-PLAN.md
  - 27-03-PLAN.md
validation_verified: 27-VALIDATION.md
---

# Phase 27 Plan Check — PASSED

**Phase:** `27-routing-setup-same-model-effort-provider-endpoints`
**Plans verified:** 3 (`27-01-PLAN.md`, `27-02-PLAN.md`, `27-03-PLAN.md`) + `27-VALIDATION.md`
**Status:** `PASSED` (0 blockers, 0 warnings)

## Coverage Summary

| Requirement | Decisions | Source Todo Bugs Covered | Plans | Status |
|---|---|---|---|---|
| `ROUTE-04` | `D-01` | Same-model routed effort (`_route_pre_turn`, `_apply_side_pick`, `validate_routed_effort()`) | `27-03` | Covered |
| `ROUTE-05` | `D-02`, `D-03` | Bugs #1, #2, #5, #8 (`/route setup` `levels` + `litellm/openrouter/`, `/route validate` strict checks, `load_strategy()` dedup, `_openrouter_attempt` keyless skip & `chain_skip_notes`) | `27-02` | Covered |
| `MODEL-10` | `D-04`, `D-05` | Bugs #3, #4, #6, #7, #9, #10 (`litellm_gateway_api_key`, `OPENAI_BASE_URL` + `api_mode: chat` across all 5 call sites, `/model` `resolve_harness_model()` validation, `first_run` `LITELLM_BASE_URL`, `model_capabilities` `match` guard, `discovery` custom endpoints & `-Instruct` retention) | `27-01`, `27-03` | Covered |

## Plan Summary

| Plan | Tasks | Files | Wave | Depends On | Status |
|---|---|---|---|---|---|
| `27-01-PLAN.md` | 2 | 13 | 1 | `[]` | Valid |
| `27-02-PLAN.md` | 2 | 8 | 1 | `[]` | Valid |
| `27-03-PLAN.md` | 2 | 10 | 2 | `["27-01", "27-02"]` | Valid |

## Verification Details

1. **Live Codebase Accuracy (`file:line` & Symbols):**
   - `strands_code_cli/dispatch/model_picker.py` (`L253-315`): `_resolve_meta_candidate(target, *, base_url=_UNSET)` avoids duplicate `ProviderConfig.load()` when called from `_validate_model_selection()`, preserves `upstream_supports_meta()` dispatch for `tests/dispatch/test_cli_entry.py:595`, and updates `tests/model/test_model_switch.py:1959` (`_boom(*_args, **_kwargs)`) for `resolve_harness_model()` kwargs forwarding.
   - `strands_code_cli/model/discovery.py` (`L62-80`, `L267-335`): `_CUSTOM_OPENAI_NON_CHAT_TOKENS` derives from `_OPENAI_NON_CHAT_TOKENS` excluding `"instruct"` so open-weight `-Instruct` chat models (`Qwen/Qwen2.5-Coder-32B-Instruct`, `meta-llama/Llama-3.3-70B-Instruct`) are retained on custom `openai` `base_url` while enforcing `not has_unsafe_chars(cleaned)`.
   - All referenced line ranges and signatures in `model/{credentials,resolve,model_capabilities,discovery,provider_id}.py`, `entry/{main,first_run}.py`, `dispatch/{model_picker,route_setup}.py`, `routing/{core,strategy,validate}.py`, and `loop/{core,routing_hook,subagent}.py` match `HEAD`.

2. **Wave 1 Disjointness & Dependency DAG:**
   - `27-01-PLAN.md` and `27-02-PLAN.md` `files_modified` sets are 100% disjoint (13 files vs 8 files, 0 overlap).
   - `27-03-PLAN.md` (`wave: 2`, `depends_on: ["27-01", "27-02"]`) runs after both Wave 1 plans complete.

3. **Static & Repo Invariants (`INVARIANTS.md` / `GEMINI.md`):**
   - **`import-linter` (7-layer DAG, 5/5 contracts):** `entry -> loop -> dispatch -> sandbox -> routing -> model | policy | memory -> cost | session | ui -> platform_io` respected (`dispatch/route_setup.py -> routing/core.py`, `routing/validate.py -> model/provider_id.py`, `loop/* -> model/resolve.py`, `entry/main.py -> model/*` are all downward). Baseline verified: `5 kept, 0 broken`.
   - **Cyclomatic complexity (`xenon --max-absolute B`, `CC <= 10`):** Verified baseline via `radon cc` and confirmed planned helper extractions (`_validate_model_selection`, `_apply_api_mode_metadata`, `_env_discovery_base_url`, `_validate_candidate_entry_extra`, `_dedupe_levels`, `_apply_pick_for_turn`) keep every modified function at `CC <= 10`.
   - **Restricted-module hygiene (`tests/cost/test_cost_context.py`):** All new env lookups live in `model/credentials.py` (`litellm_gateway_api_key`, `anthropic_base_url`, `meta_custom_base_url`) and `entry/first_run.py`; zero `os.environ`/`os.getenv` tokens and zero unnegated `"budget"`/`"enforce"`/`"quota"`/`"halt"` substrings appear in restricted `entry/main.py`, `model/{resolve,discovery}.py`, `dispatch/`, or `loop/` plans.
   - **`D-24`:** Zero edits to `strands_code_agent/`.

4. **Nyquist Compliance & Pre-Existing Test Alignment:**
   - All 6 `<automated>` `<verify>` commands across `27-01..27-03` match `27-VALIDATION.md` character-for-character.
   - `27-01` Task 1 aligns `tests/model/test_model_switch.py:1959`, `27-02` Task 1 aligns legacy `test_router_setup.py` / `test_routing_strategy.py` fixtures, and `27-03` Task 1 aligns all 4 pre-existing `NOVA_MICRO`/same-model bypass tests (`test_routing.py:945-958, 1013-1034`; `test_loop_routing.py:210-231, 1472-1503`) so every task `<verify>` gate passes independently.

5. **Context, Docs & Todo Lifecycle:**
   - All `D-01`..`D-05` decisions honored; deferred Phase 28–29 (`ROUTE-06`..`ROUTE-10`) excluded.
   - `27-03` Task 2 syncs `docs/ROUTING.md` and `docs/QUICKSTART.md`, archives both Phase 27 todos to `.planning/todos/done/`, and runs the full repo test + CI verification suite.
