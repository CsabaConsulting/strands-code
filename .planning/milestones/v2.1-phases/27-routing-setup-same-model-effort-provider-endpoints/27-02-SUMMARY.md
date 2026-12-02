---
phase: 27-routing-setup-same-model-effort-provider-endpoints
plan: "02"
subsystem: routing
tags: [route-setup, route-validate, openrouter, effort-levels, deduplication]
requires: []
provides:
  - "`KNOWN_PROVIDERS` exported from `strands_code_cli/model/provider_id.py` for candidate provider resolvability checks (`D-02`)"
  - "`default_levels_for_model()` in `strands_code_cli/routing/core.py` and `litellm/openrouter/` catalog prefixing + auto-derived `levels` emission in `/route setup` (`strands_code_cli/dispatch/route_setup.py`, `D-02`)"
  - "Strict `_validate_candidates()` in `strands_code_cli/routing/validate.py` failing closed on missing/empty `levels`, duplicate `levels`, duplicate candidate IDs, and unknown provider prefixes (`D-02`)"
  - "Order-preserving candidate ID and `levels` deduplication in `load_strategy()` (`_dedupe_levels()`, `_parse_candidates_list()`) in `strands_code_cli/routing/strategy.py` (`D-02`)"
  - "Keyless `None` return in `_openrouter_attempt()` (`strands_code_cli/routing/core.py`) and `and engine.decision_model` guard in `chain_skip_notes()` (`strands_code_cli/routing/strategy.py`, `D-03`)"
affects:
  - strands_code_cli/model/provider_id.py
  - strands_code_cli/routing/core.py
  - strands_code_cli/routing/strategy.py
  - strands_code_cli/routing/validate.py
  - strands_code_cli/dispatch/route_setup.py
  - tests/dispatch/test_router_setup.py
  - tests/routing/test_routing_strategy.py
  - tests/routing/test_routing.py
tech-stack:
  added: []
  patterns:
    - "Auto-derived candidate `levels` via `_effort_supported_by_target()` (`[lvl for lvl in ('low', 'medium', 'high') if supported] or ['off']`) ensuring `/route setup` output immediately passes `validate_routed_effort()`"
    - "Two-part strict candidate validation (`_validate_candidate_levels()` + `_validate_candidate_provider_and_dup()`) keeping `_validate_candidates()` at `CC <= 8`"
key-files:
  created:
    - .planning/phases/27-routing-setup-same-model-effort-provider-endpoints/27-02-SUMMARY.md
  modified:
    - strands_code_cli/model/provider_id.py
    - strands_code_cli/routing/core.py
    - strands_code_cli/routing/strategy.py
    - strands_code_cli/routing/validate.py
    - strands_code_cli/dispatch/route_setup.py
    - tests/dispatch/test_router_setup.py
    - tests/routing/test_routing_strategy.py
    - tests/routing/test_routing.py
decisions:
  - "Note that `litellm/openrouter/...` models do not pass `supports_reasoning()` (aggregator thinking block translation is unverified in `model_switch.py` and `strands_harness.models._PROVIDERS['litellm'].thinking_levels == ()`), so `default_levels_for_model()` derives `['off']` for `litellm/openrouter/...` picks and `['low', 'medium', 'high']` for direct reasoning models like `anthropic/claude-sonnet-4-6` and `openai/gpt-5.2` — matching runtime `validate_routed_effort()` exactly"
  - "Kept `_strategy_yaml()` unchanged for `TestStrategyLoad` in `tests/routing/test_routing_strategy.py` and added `_valid_strategy_yaml()` for `TestRouteValidate` and `TestOptInDecisionsAPIAndLLMStrategy`, plus added `OPENROUTER_API_KEY` setup in two existing `decide_via_openrouter` mock tests in `tests/routing/test_routing.py` (`test_llm_engine_bypasses_gate_and_uncertain_holds_without_fallback`, `test_single_candidate_effort_hold_and_empty_chain_fallback`) affected by the keyless `_openrouter_attempt()` skip"
requirements-completed:
  - ROUTE-05
status: complete
completed: "2026-12-01T20:49:37Z"
---

# Phase 27 Plan 02: `/route setup`, Strict `/route validate`, Duplicate Deduplication & OpenRouter Engine Skip Summary

Resolved all 4 routing-setup, strategy-validation, duplicate-handling, and OpenRouter engine-chain skip bugs (`ROUTE-05`, `D-02`, `D-03`) with regression coverage and zero violations of `CC <= 10`, restricted-module hygiene, `lint-imports` (`5/5`), or `D-24`.

## Summary of Changes
- **Shared Provider Registry (`D-02`, `T-27-04`):**
  - Exported `KNOWN_PROVIDERS` (`frozenset({"bedrock", "bedrock-mantle", "anthropic", "google", "openai", "meta", "litellm", "ollama"})`) in [strands_code_cli/model/provider_id.py](../../../strands_code_cli/model/provider_id.py).
- **Auto-Derived `levels` & `litellm/openrouter/` Setup Prefixing (`D-02`, `T-27-04`):**
  - Added `default_levels_for_model(model_id)` in [strands_code_cli/routing/core.py](../../../strands_code_cli/routing/core.py) deriving `[lvl for lvl in ("low", "medium", "high") if _effort_supported_by_target(model_id, lvl)] or ["off"]`.
  - Added `_prefix_openrouter_candidates()` in [strands_code_cli/dispatch/route_setup.py](../../../strands_code_cli/dispatch/route_setup.py) and applied it inside `_setup_gather_candidates()` when selections come from the live OpenRouter catalog (leaving offline manually typed IDs untouched).
  - Updated `_setup_finalize()` in [strands_code_cli/dispatch/route_setup.py](../../../strands_code_cli/dispatch/route_setup.py) to emit `{"id": candidate, "levels": default_levels_for_model(candidate)}` for each candidate without extra prompts.
- **Strict `/route validate` & Loader Deduplication (`D-02`, `T-27-04`, `T-27-05`):**
  - Added `_validate_candidate_levels()`, `_validate_candidate_provider_and_dup()`, and `_validate_candidate_entry_extra()` in [strands_code_cli/routing/validate.py](../../../strands_code_cli/routing/validate.py), updating `_validate_candidates()` to fail closed with `INVALID` + `fix:` lines on missing/empty `levels`, duplicate `levels` (including YAML bool `[on, true]`), duplicate candidate IDs, and unresolvable provider prefixes (`provider_of(normalize_model_ref(id)) not in KNOWN_PROVIDERS` or empty model tail).
  - Added `_dedupe_levels()` and updated `_parse_candidate()` and `_parse_candidates_list()` in [strands_code_cli/routing/strategy.py](../../../strands_code_cli/routing/strategy.py) to deduplicate candidate IDs and `levels` order-preservingly with logged warnings.
- **Keyless OpenRouter Skip & `chain_skip_notes` Guard (`D-03`):**
  - Updated `_openrouter_attempt()` in [strands_code_cli/routing/core.py](../../../strands_code_cli/routing/core.py) to return `None` when `read_env_api_key("OPENROUTER_API_KEY")` is unset so prior engine errors (`native 503`, `local unready`) are preserved.
  - Guarded `"openrouter" in order and engine.decision_model and not read_env_api_key("OPENROUTER_API_KEY")` in `chain_skip_notes()` in [strands_code_cli/routing/strategy.py](../../../strands_code_cli/routing/strategy.py).
- **Fixture Alignment & Regression Tests:**
  - Aligned legacy validation/setup fixtures in [tests/dispatch/test_router_setup.py](../../../tests/dispatch/test_router_setup.py), [tests/routing/test_routing_strategy.py](../../../tests/routing/test_routing_strategy.py), and [tests/routing/test_routing.py](../../../tests/routing/test_routing.py).
  - Added `TestRouteSetupLevelsAndPrefixing`, `TestPhase27RouteValidateAndDedup`, and `TestPhase27OpenRouterKeylessSkip`.

## Deviations from Plan
- **Clarification on `default_levels_for_model("litellm/openrouter/anthropic/claude-sonnet-4.6")`:** Implementing the exact `<action>` formula (`[lvl for lvl in ("low", "medium", "high") if _effort_supported_by_target(model_id, lvl)] or ["off"]`) yields `["off"]` for `litellm/openrouter/...` models (because `supports_reasoning()` and `strands_harness.models._PROVIDERS["litellm"].thinking_levels` intentionally fail closed for aggregators) and `["low", "medium", "high"]` for direct reasoning models (`anthropic/claude-sonnet-4-6`, `openai/gpt-5.2`). Tests reflect this exact runtime invariant so `/route setup` output passes `validate_routed_effort()` immediately.
- **Legacy `test_routing.py` mock key alignment (`[Rule 1 - Bug]`):** Added `monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")` in `test_llm_engine_bypasses_gate_and_uncertain_holds_without_fallback` and `test_single_candidate_effort_hold_and_empty_chain_fallback` in [tests/routing/test_routing.py](../../../tests/routing/test_routing.py) so those tests still exercise their mocked `decide_via_openrouter` paths now that `_openrouter_attempt()` skips when `OPENROUTER_API_KEY` is unset.

## Verification
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/dispatch/test_router_setup.py tests/routing/ tests/cost/test_cost_context.py -q` -> `512 passed, 6 deselected, 2 warnings in 16.83s`
- `uv run --group dev ruff check strands_code_cli tests scripts` -> `All checks passed!`
- `uv run --group dev ruff format --check strands_code_cli tests scripts` -> `186 files already formatted`
- `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts` -> exited `0` (`CC <= 10`)
- `uv run --group dev lint-imports` -> `Contracts: 5 kept, 0 broken.`
- `git diff -- strands_code_agent/` -> empty (`D-24` preserved)

## Self-Check: PASSED
