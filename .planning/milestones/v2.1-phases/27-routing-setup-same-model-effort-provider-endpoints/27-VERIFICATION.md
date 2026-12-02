---
phase: 27-routing-setup-same-model-effort-provider-endpoints
verified: 2026-12-01T21:07:35Z
head: c11451d
status: passed
score: 10/10
requirements_verified:
  - ROUTE-04
  - ROUTE-05
  - MODEL-10
behavior_unverified: 0
---

# Phase 27 Verification Report (`ROUTE-04`, `ROUTE-05`, `MODEL-10`)

**Phase Goal:** Fix all 11 routing & endpoint resolution bugs so `/route setup` generates working strategies out of the box, same-model routed effort actually updates `agent.model`, and custom `base_url` / `api_mode` / discovery behave consistently across providers.
**Verified on `HEAD`:** `c11451d` (`27-01`: `ed377dc`, `27-02`: `392df7b`, `27-03`: `c11451d`)
**Status:** **PASSED (`3/3` Roadmap Success Criteria, `10/10` Plan Must-Have Truths, `3/3` Requirements, `5/5` Locked Decisions, `11/11` Audit Bugs, `9/9` Threat Mitigations)**

---

## 1. Roadmap Success Criteria & Plan Must-Have Truths

### Roadmap Success Criteria (`ROADMAP.md`)

| # | Success Criterion | Status | Codebase & Live Verification Evidence |
|---|---|---|---|
| 1 | Same-model routed effort shifts (including single-candidate strategies and `/btw` side spawns) validate `pick.effort` via `validate_routed_effort()` and re-resolve `agent.model` whenever `pick.effort != current_effort` without cross-model history conversion churn. | ✓ VERIFIED | `strands_code_cli/routing/core.py:543,579,711` invokes `validate_routed_effort()` unconditionally across single-candidate 1-level, single-candidate multi-level, and multi-candidate `_evaluate_model_answer()` paths (no `!= current_model` bypass). `strands_code_cli/loop/routing_hook.py:207-218,419-573,634-662` tracks `agent._active_effort` (`_active_effort_of()`, `_set_active_effort()`), routes same-model changed-effort picks through `_apply_pick_for_turn()` -> `_apply_same_model_effort()` calling `apply_switch(agent, pick.model, pick.model, effort=pick.effort)` without `apply_model_action` / `convert_history` / `RichHistory.save()`, updates `_set_active_effort(agent, pick.effort)` in `_apply_routed_pick()`, and holds cleanly via `_hold_main_pick()` on validation/resolve failures. `_apply_side_pick()` (`strands_code_cli/loop/routing_hook.py:351-390`) skips resolve only when `pick.model == current_model and pick.effort == _active_effort_of(kwargs.get("_parent_agent"))`, otherwise validates effort and rebuilds `kwargs["model"]` + `kwargs["effort"]`. `strands_code_cli/loop/core.py:1201` clears `loop_routing_mod._set_active_effort(agent, None)` on explicit `/model` switches. Verified by `TestPhase27UnconditionalEffortValidation`, `TestPhase27SameModelEffort`, and `TestPhase27BtwSameModelEffortAndEndpoint`. |
| 2 | `/route setup` emits default `levels` and `litellm/openrouter/` IDs for OpenRouter selections; `/route validate` rejects empty/missing `levels`, unresolvable providers, and duplicate candidates/levels; `_openrouter_attempt` skips cleanly when `OPENROUTER_API_KEY` is unset (preserving prior engine failure diagnostics), and `chain_skip_notes` skips warning when `decision_model` is unset. | ✓ VERIFIED | `strands_code_cli/routing/core.py:905-912` adds `default_levels_for_model(model_id)` (`[lvl for lvl in ("low", "medium", "high") if _effort_supported_by_target(model_id, lvl)] or ["off"]`). `strands_code_cli/dispatch/route_setup.py:556-563,587-604,698-705` prefixes OpenRouter catalog picks with `litellm/openrouter/` via `_prefix_openrouter_candidates()` (leaving offline manual IDs untouched) and emits `{"id": candidate, "levels": default_levels_for_model(candidate)}` in `_setup_finalize()`. `strands_code_cli/model/provider_id.py:5-17` exports `KNOWN_PROVIDERS`. `strands_code_cli/routing/validate.py:269-322` (`_validate_candidate_levels()`, `_validate_candidate_provider_and_dup()`, `_validate_candidate_entry_extra()`) rejects missing/empty `levels`, duplicate `levels` (including YAML bools `[on, true]`), duplicate candidate IDs, and unresolvable provider prefixes/empty tails with `INVALID` + `fix:` lines. `strands_code_cli/routing/strategy.py:190-214,315-334` (`_dedupe_levels()`, `_parse_candidates_list()`) deduplicate hand-edited strategies order-preservingly with logged warnings. `strands_code_cli/routing/core.py:254-265` returns `None` from `_openrouter_attempt()` when `read_env_api_key("OPENROUTER_API_KEY")` is unset, and `strands_code_cli/routing/strategy.py:518-523` guards `and engine.decision_model` in `chain_skip_notes()`. Verified by `TestRouteSetupLevelsAndPrefixing`, `TestPhase27RouteValidateAndDedup`, and `TestPhase27OpenRouterKeylessSkip`. |
| 3 | `litellm/` custom `base_url` forwards resolved `LITELLM_API_KEY` / `OPENROUTER_API_KEY` into `client_args["api_key"]`; `api_mode: chat` with `OPENAI_BASE_URL` works across launch, `/model`, `/btw`, routing, and `subagent`; `/model litellm/<id>` validates via `resolve_harness_model()`; `first_run` accepts `litellm/openrouter/...` under `LITELLM_BASE_URL`; `model_capabilities.py` ignores falsy non-dict `match` entries; `discovery.py` lists custom OpenAI-compatible models and checks `ANTHROPIC_BASE_URL`/`META_BASE_URL`. | ✓ VERIFIED | `strands_code_cli/model/credentials.py:78-100,125-136` adds `litellm_gateway_api_key()` (`litellm/openrouter/...` -> `OPENROUTER_API_KEY` then `LITELLM_API_KEY`; other `litellm/...` -> `LITELLM_API_KEY` then `OPENROUTER_API_KEY`; never `OPENAI_API_KEY`; `None` when keyless), `anthropic_base_url()`, and `meta_custom_base_url()`. `strands_code_cli/model/resolve.py:355-407,444-467` and `strands_code_cli/entry/main.py:121-137` explicitly populate `client_args["api_key"]` (falling back to `"not-required"` when keyless). `strands_code_cli/model/resolve.py:360-375` adds `effective_api_mode_for()`, wired across all 5 active call sites: launch (`entry/main.py:399-405` `_resolve_launch_model_config()` & `entry/main.py:204-228` `_apply_api_mode_metadata()`/`_apply_initial_endpoint_metadata()`), `/model` switch (`model/resolve.py:794-800` `apply_switch()`), `/model` validation (`dispatch/model_picker.py:282-315` `_validate_model_selection()`), `subagent` (`loop/subagent.py:117-121` `_resolve_spec_model()`), and `/btw` (`loop/routing_hook.py:237-241` `_resolve_side_routed_model()`). `dispatch/model_picker.py:253-280,282-335` validates `/model <id>` via `resolve_harness_model()` with scoped `ProviderConfig` `base_url`/`api_mode` and `_UNSET` sentinel on `_resolve_meta_candidate()`. `entry/first_run.py:106` maps `"openrouter": "LITELLM_BASE_URL"`. `model/model_capabilities.py:94-98` defaults `match` strictly when `raw_match is None`. `model/discovery.py:86-88,291-315,334,354` adds `_CUSTOM_OPENAI_NON_CHAT_TOKENS`, `_is_custom_openai_model()`, and `_env_discovery_base_url()`. Verified by `TestModel10ProviderEndpointsAndDiscovery`, `TestModel10LaunchAndModelValidation`, `test_falsy_non_dict_match_values_ignored`, `test_keyless_litellm_openrouter_under_litellm_base_url`, `test_resolve_spec_model_preserves_chat_mode_under_openai_base_url`, and `TestPhase27BtwSameModelEffortAndEndpoint`. |

### Observable Truths (`27-01`, `27-02`, `27-03` Plan `must_haves`)

| # | Truth (Source Plan) | Status | Evidence |
|---|---|---|---|
| 1 | `litellm/` custom `base_url` gateways explicitly set `client_args['api_key']` using provider-scoped precedence without leaking `OPENAI_API_KEY` (`27-01`, `D-04`) | ✓ VERIFIED | `credentials.py:78-100`, `resolve.py:355-407,458-466`, `entry/main.py:131-134`, `tests/model/test_model_switch.py:6333-6401`, `tests/dispatch/test_cli_entry.py:648-659` |
| 2 | `api_mode: chat` paired with `OPENAI_BASE_URL` is preserved via `effective_api_mode_for()` across launch, `/model`, and `subagent`, while `/model <id>` validates via `resolve_harness_model()` (`27-01`, `D-04`) | ✓ VERIFIED | `resolve.py:360-375,794-800`, `entry/main.py:204-228,399-405`, `dispatch/model_picker.py:282-335`, `loop/subagent.py:117-121`, `tests/model/test_model_switch.py:6402-6419`, `tests/dispatch/test_cli_entry.py:617-679`, `tests/entry/test_subagent.py:825-834` |
| 3 | `entry/first_run.py` accepts keyless `--model litellm/openrouter/...` under `LITELLM_BASE_URL`, `model_capabilities.py` rejects falsy non-dict `match` values, and `discovery.py` lists non-OpenAI chat models on custom `base_url` + `ANTHROPIC_BASE_URL`/`META_BASE_URL` (`27-01`, `D-05`) | ✓ VERIFIED | `entry/first_run.py:106,156-160`, `model_capabilities.py:94-98`, `discovery.py:86-88,291-315,334,354`, `tests/entry/test_first_run.py:844-865`, `tests/model/test_model_capabilities.py:97-110`, `tests/model/test_model_switch.py:6421-6463` |
| 4 | `/route setup` prefixes live OpenRouter catalog picks with `litellm/openrouter/` and populates auto-derived `levels` (`27-02`, `D-02`) | ✓ VERIFIED | `dispatch/route_setup.py:556-563,587-604,698-705`, `routing/core.py:905-912`, `tests/dispatch/test_router_setup.py:730-844` |
| 5 | `/route validate` fails closed on missing/empty `levels`, unresolvable provider prefixes, duplicate candidate IDs, or duplicate `levels`, while `load_strategy()` deduplicates order-preservingly (`27-02`, `D-02`) | ✓ VERIFIED | `model/provider_id.py:5-17`, `routing/validate.py:269-348`, `routing/strategy.py:190-223,315-334`, `tests/routing/test_routing_strategy.py:2006-2124` |
| 6 | `_openrouter_attempt()` returns `None` when `OPENROUTER_API_KEY` is unset, and `chain_skip_notes()` guards `and engine.decision_model` (`27-02`, `D-03`) | ✓ VERIFIED | `routing/core.py:254-265`, `routing/strategy.py:518-523`, `tests/routing/test_routing.py:3256-3316`, `tests/routing/test_routing_strategy.py:2125-2140` |
| 7 | Same-model routed effort shifts validate `pick.effort`, re-resolve `agent.model` via effort-only `apply_switch(..., effort=pick.effort)` without history/stash churn, and update `_active_effort` (`27-03`, `D-01`) | ✓ VERIFIED | `loop/routing_hook.py:207-218,419-573,634-662`, `tests/loop/test_loop_routing.py:2083-2259` |
| 8 | `/btw` side spawns keeping `current_model` validate `pick.effort` and rebuild `kwargs["model"]` + `kwargs["effort"]` when `pick.effort != _active_effort`, while `_resolve_side_routed_model()` preserves `api_mode: chat` under `OPENAI_BASE_URL` (`27-03`, `D-01`, `D-04`) | ✓ VERIFIED | `loop/routing_hook.py:221-244,351-390`, `loop/core.py:179-193`, `tests/loop/test_btw.py:2328-2436` |
| 9 | `validate_routed_effort()` runs unconditionally on picked effort in `routing/core.py` (`_decide_single_candidate` and `_evaluate_model_answer`) (`27-03`, `D-01`) | ✓ VERIFIED | `routing/core.py:543,579,711`, `tests/routing/test_routing.py:3318-3368` |
| 10 | Explicit `/model` switches reset `_active_effort` to `None`, `docs/ROUTING.md` and `docs/QUICKSTART.md` reflect Phase 27 behavior, both Phase 27 todos are archived to `.planning/todos/done/`, and all repo CI gates pass (`27-03`, `D-01`..`D-05`) | ✓ VERIFIED | `loop/core.py:1201`, `docs/ROUTING.md:53-70,205-216`, `docs/QUICKSTART.md:105-126,243-257`, `.planning/todos/done/`, `tests/loop/test_loop_routing.py:2260-2285`, live gates exit `0` |

---

## 2. Requirements, Locked Decisions & 11-Bug Matrix

### Requirements (`REQUIREMENTS.md`)

| Requirement | Source Plans | Description | Status | Evidence |
|---|---|---|---|---|
| `ROUTE-04` | `27-03` | Live same-model routed effort tracking & effort-only `apply_switch()`, `/btw` `_apply_side_pick()` effort rebuild, `/model` `_active_effort` reset, and unconditional `validate_routed_effort()` | ✓ SATISFIED | `routing/core.py:543,579,711`, `loop/routing_hook.py:207-218,351-390,419-573`, `loop/core.py:1201`, `tests/routing/test_routing.py:3318-3368`, `tests/loop/test_loop_routing.py:2083-2285`, `tests/loop/test_btw.py:2328-2399`. |
| `ROUTE-05` | `27-02` | `/route setup` `litellm/openrouter/` prefixing & `default_levels_for_model()`, strict `/route validate` (`levels`, `KNOWN_PROVIDERS`, duplicates), `load_strategy()` dedup, keyless `_openrouter_attempt` `None` skip, and `chain_skip_notes` `decision_model` guard | ✓ SATISFIED | `model/provider_id.py:5-17`, `dispatch/route_setup.py:556-563,587-604,698-705`, `routing/core.py:254-265,905-912`, `routing/validate.py:269-348`, `routing/strategy.py:190-223,315-334,518-523`, `tests/dispatch/test_router_setup.py:730-844`, `tests/routing/test_routing_strategy.py:2006-2140`, `tests/routing/test_routing.py:3256-3316`. |
| `MODEL-10` | `27-01`, `27-03` | `litellm_gateway_api_key()` precedence & `"not-required"` fallback, `effective_api_mode_for()` across all 5 `OPENAI_BASE_URL` + `api_mode: chat` sites, `/model <id>` `resolve_harness_model()` validation, `first_run` `LITELLM_BASE_URL`, `model_capabilities` `raw_match is None`, and `discovery` custom OpenAI models + `ANTHROPIC_BASE_URL`/`META_BASE_URL` | ✓ SATISFIED | `model/credentials.py:78-100,125-136`, `model/resolve.py:355-407,444-467,794-800`, `entry/main.py:121-137,204-228,399-405`, `dispatch/model_picker.py:253-335`, `loop/subagent.py:117-121`, `loop/routing_hook.py:237-241`, `entry/first_run.py:106,156-160`, `model/model_capabilities.py:94-98`, `model/discovery.py:86-88,291-315,334,354`. |

### Locked Decisions (`27-CONTEXT.md`)

| Decision | Summary | Status | Evidence |
|---|---|---|---|
| `D-01` | Live same-model routed effort (`_route_pre_turn`, `_apply_same_model_effort`, `_apply_side_pick`, `_active_effort` reset on `/model`) + unconditional `validate_routed_effort()` | ✓ VERIFIED | `routing/core.py:543,579,711`, `loop/routing_hook.py:207-218,351-390,419-573`, `loop/core.py:1201`. |
| `D-02` | `/route setup` `litellm/openrouter/` prefixing & `default_levels_for_model()`, strict `/route validate` (`KNOWN_PROVIDERS`, `levels`, duplicates), order-preserving `load_strategy()` deduplication | ✓ VERIFIED | `model/provider_id.py:5-17`, `dispatch/route_setup.py:556-563,587-604,698-705`, `routing/core.py:905-912`, `routing/validate.py:269-348`, `routing/strategy.py:190-223,315-334`. |
| `D-03` | `_openrouter_attempt()` `None` skip when `OPENROUTER_API_KEY` unset + `and engine.decision_model` guard in `chain_skip_notes()` | ✓ VERIFIED | `routing/core.py:254-265`, `routing/strategy.py:518-523`. |
| `D-04` | `litellm_gateway_api_key()`, `OPENAI_BASE_URL` + `api_mode: chat` preserved across all 5 active sites (`entry/main.py`, `model/resolve.py`, `dispatch/model_picker.py`, `loop/subagent.py`, `loop/routing_hook.py`), and `/model <id>` validation via `resolve_harness_model()` | ✓ VERIFIED | `model/credentials.py:78-100`, `model/resolve.py:355-407,458-466,794-800`, `entry/main.py:121-137,204-228,399-405`, `dispatch/model_picker.py:253-335`, `loop/subagent.py:117-121`, `loop/routing_hook.py:237-241`. |
| `D-05` | `first_run` `LITELLM_BASE_URL` for `openrouter`, `model_capabilities` `raw_match is None`, `discovery` custom OpenAI chat models + `ANTHROPIC_BASE_URL`/`META_BASE_URL` | ✓ VERIFIED | `entry/first_run.py:106`, `model/model_capabilities.py:94-98`, `model/credentials.py:125-136`, `model/discovery.py:86-88,291-315,334,354`. |

### All 11 Audit Bugs Matrix (`.planning/todos/done/`)

| Bug # | Source Todo & Severity | Summary | Status | Live `HEAD` Verification |
|---|---|---|---|---|
| `#0` | Same-model effort todo (`HIGH`) | Same-model routed effort not applied to `agent.model` / `/btw` + `validate_routed_effort()` bypassed on `current_model` | ✓ FIXED | `routing/core.py:543,579,711`; `loop/routing_hook.py:207-218,351-390,419-573`; `loop/core.py:1201`. |
| `#1` | 10-bug audit (`HIGH`) | `/route setup` emits candidates without `levels`, `/route validate` reports `VALID`, runtime `decide()` holds every turn | ✓ FIXED | `routing/core.py:905-912`; `dispatch/route_setup.py:698-702`; `routing/validate.py:269-277`. |
| `#2` | 10-bug audit (`HIGH`) | `/route setup` writes raw unprefixed OpenRouter catalog IDs that fail `resolve_harness_model()` | ✓ FIXED | `dispatch/route_setup.py:556-563,593-594`; `model/provider_id.py:5-17`; `routing/validate.py:301-311`. |
| `#3` | 10-bug audit (`HIGH`) | `litellm/` custom `base_url` crashes with `OpenAIError` or leaks `OPENAI_API_KEY` when `LITELLM_API_KEY` is set | ✓ FIXED | `model/credentials.py:78-100`; `model/resolve.py:355-407,458-466`; `entry/main.py:131-134`. |
| `#4` | 10-bug audit (`HIGH`) | `api_mode: chat` + `OPENAI_BASE_URL` dropped at launch, `/model`, `/btw`, routing, and `subagent` | ✓ FIXED | `model/resolve.py:360-375,794-800`; `entry/main.py:204-228,399-405`; `dispatch/model_picker.py:311`; `loop/subagent.py:117-121`; `loop/routing_hook.py:237-241`. |
| `#5` | 10-bug audit (`MEDIUM`) | `_openrouter_attempt` fails instead of returning `None` when `OPENROUTER_API_KEY` unset; `chain_skip_notes` warns without `decision_model` | ✓ FIXED | `routing/core.py:254-265`; `routing/strategy.py:518-523`. |
| `#6` | 10-bug audit (`MEDIUM`) | `/model litellm/<id>` validates via raw `resolve_model()` instead of `resolve_harness_model()` | ✓ FIXED | `dispatch/model_picker.py:253-335`. |
| `#7` | 10-bug audit (`LOW`) | `entry/first_run.py` rejects keyless `--model litellm/openrouter/...` when `LITELLM_BASE_URL` is set | ✓ FIXED | `entry/first_run.py:106,156-160`. |
| `#8` | 10-bug audit (`LOW`) | Duplicate candidate IDs / `levels` validate as `VALID` and collapse to 1-choice questions | ✓ FIXED | `routing/validate.py:278-300`; `routing/strategy.py:190-214,315-334`. |
| `#9` | 10-bug audit (`LOW`) | `model_capabilities.py` widens malformed falsy `match` values (`[]`, `""`, `false`, `0`) into `{}` wildcards | ✓ FIXED | `model/model_capabilities.py:94-98`. |
| `#10` | 10-bug audit (`LOW`) | `discovery.py` drops non-OpenAI chat IDs on custom `base_url` and ignores `ANTHROPIC_BASE_URL`/`META_BASE_URL` | ✓ FIXED | `model/credentials.py:125-136`; `model/discovery.py:86-88,291-315,334,354`. |

---

## 3. STRIDE Threat Register Verification (`27-01`, `27-02`, `27-03`)

| Threat ID | Component | Severity | Mitigation Verified on `HEAD` | Status |
|---|---|---|---|---|
| `T-27-01` | `model/credentials.py`, `resolve.py`, `entry/main.py` | high | `litellm_gateway_api_key()` reads strictly `OPENROUTER_API_KEY` / `LITELLM_API_KEY` in provider-scoped order and defaults to `"not-required"`, never forwarding `OPENAI_API_KEY`. | ✓ MITIGATED |
| `T-27-02` | `model/model_capabilities.py:_parse_match_fields` | medium | Uses `raw_match = entry.get("match"); match = {} if raw_match is None else raw_match` so `[]`, `""`, `False`, `0` fail `isinstance(match, dict)` instead of becoming global wildcards. | ✓ MITIGATED |
| `T-27-03` | `entry/main.py`, `model/{resolve,discovery}.py`, `dispatch/model_picker.py`, `loop/subagent.py` | low | All `os.environ` lookups isolated inside `model/credentials.py` and `entry/first_run.py`; `_validate_base_url` enforced on all custom env URLs; `tests/cost/test_cost_context.py` and `lint-imports` (`5/5`) pass. | ✓ MITIGATED |
| `T-27-04` | `dispatch/route_setup.py`, `routing/validate.py`, `model/provider_id.py` | medium | Live OpenRouter catalog picks prefixed with `litellm/openrouter/` and `_validate_candidate_provider_and_dup()` rejects providers outside `KNOWN_PROVIDERS` or empty tails. | ✓ MITIGATED |
| `T-27-05` | `routing/strategy.py`, `routing/validate.py` | medium | Missing/empty `levels` and duplicate IDs/`levels` fail `/route validate`; `load_strategy()` deduplicates order-preservingly (`_dedupe_levels()`, `_parse_candidates_list()`). | ✓ MITIGATED |
| `T-27-06` | `dispatch/route_setup.py`, `routing/core.py` | low | Zero `os.environ` references in `dispatch/route_setup.py`; restricted-module hygiene and DAG gates pass. | ✓ MITIGATED |
| `T-27-07` | `routing/core.py`, `loop/routing_hook.py` | high | `validate_routed_effort()` enforced unconditionally in `_decide_single_candidate`, `_evaluate_model_answer`, `_apply_same_model_effort`, and `_apply_side_pick`, holding cleanly on unsupported efforts. | ✓ MITIGATED |
| `T-27-08` | `loop/routing_hook.py:_resolve_side_routed_model` | medium | `api_mode` resolved via `effective_api_mode_for()` so `OPENAI_BASE_URL` + `api_mode: chat` routes `/btw` traffic to the configured custom chat endpoint. | ✓ MITIGATED |
| `T-27-09` | `loop/*`, `routing/core.py`, `strands_code_agent/` | low | `tests/cost/test_cost_context.py`, `lint-imports` (`5/5`), `xenon --max-absolute B`, and `git diff ee42ea2 -- strands_code_agent/` empty (`D-24`) all pass. | ✓ MITIGATED |

---

## 4. Artifacts, Key Links, Docs, Todos & Hygiene Checks

### Modified Implementation, Test, Doc & Todo Artifacts (3-Level Check)

| Artifact | Exists | Substantive | Wired | Details |
|---|---|---|---|---|
| `strands_code_cli/model/credentials.py` | ✓ | ✓ | ✓ | `_first_nonempty_key`, `litellm_gateway_api_key`, `_validated_env_base_url`, `anthropic_base_url`, `meta_custom_base_url` wired into `resolve.py`, `entry/main.py`, `discovery.py`. |
| `strands_code_cli/model/resolve.py` | ✓ | ✓ | ✓ | `_litellm_client_api_key`, `effective_api_mode_for`, `_default_endpoint_api_key`, `_configure_openai_or_meta_base_url`, `_build_openai_chat_model`, `apply_switch`, and `_model_switch.upstream_supports_meta()` module lookup. |
| `strands_code_cli/model/model_capabilities.py` | ✓ | ✓ | ✓ | `_parse_match_fields` strict `raw_match is None` defaulting. |
| `strands_code_cli/model/discovery.py` | ✓ | ✓ | ✓ | `_CUSTOM_OPENAI_NON_CHAT_TOKENS`, `_is_custom_openai_model`, `_env_discovery_base_url`, `_scoped_discovery_base_url`, `_discover_openai_models`. |
| `strands_code_cli/model/provider_id.py` | ✓ | ✓ | ✓ | Exports `KNOWN_PROVIDERS` wired into `routing/validate.py`. |
| `strands_code_cli/dispatch/model_picker.py` | ✓ | ✓ | ✓ | `_UNSET` sentinel on `_resolve_meta_candidate` and `_validate_model_selection` wired into `_model_message`. |
| `strands_code_cli/dispatch/route_setup.py` | ✓ | ✓ | ✓ | `_prefix_openrouter_candidates` in `_setup_gather_candidates` and `default_levels_for_model` in `_setup_finalize`. |
| `strands_code_cli/entry/main.py` | ✓ | ✓ | ✓ | `_build_chat_completions_adapter` (`litellm_gateway_api_key`), `_apply_api_mode_metadata`, `_apply_initial_endpoint_metadata`, `_resolve_launch_model_config`. |
| `strands_code_cli/entry/first_run.py` | ✓ | ✓ | ✓ | `_ENV_BASE_URL_VARS["openrouter"] = "LITELLM_BASE_URL"` honored in `_check_env_keyed_provider`. |
| `strands_code_cli/loop/subagent.py` | ✓ | ✓ | ✓ | `_resolve_spec_model` wired with `effective_api_mode_for`. |
| `strands_code_cli/routing/core.py` | ✓ | ✓ | ✓ | Keyless `None` skip in `_openrouter_attempt`, unconditional `validate_routed_effort` in `_decide_single_candidate` & `_evaluate_model_answer`, and `default_levels_for_model`. |
| `strands_code_cli/routing/strategy.py` | ✓ | ✓ | ✓ | `_dedupe_levels`, `_parse_candidates_list` candidate deduplication, and `and engine.decision_model` in `chain_skip_notes`. |
| `strands_code_cli/routing/validate.py` | ✓ | ✓ | ✓ | `_validate_candidate_levels`, `_validate_candidate_provider_and_dup`, `_validate_candidate_entry_extra` wired into `_validate_candidates`. |
| `strands_code_cli/loop/routing_hook.py` | ✓ | ✓ | ✓ | `_active_effort_of`, `_set_active_effort`, `_hold_main_pick`, `_apply_same_model_effort`, `_apply_pick_for_turn`, `_apply_side_pick`, and `effective_api_mode_for` in `_resolve_side_routed_model`. |
| `strands_code_cli/loop/core.py` | ✓ | ✓ | ✓ | `_handle_model_switch_action` clears `loop_routing_mod._set_active_effort(agent, None)` on explicit `/model` switches. |
| `docs/ROUTING.md` & `docs/QUICKSTART.md` | ✓ | ✓ | ✓ | Synced with `/route setup` `litellm/openrouter/` + auto-derived `levels`, strict `/route validate`, live same-model effort, `litellm/` gateway key precedence, `OPENAI_BASE_URL` + `api_mode: chat`, `LITELLM_BASE_URL`, and custom discovery (`ANTHROPIC_BASE_URL`/`META_BASE_URL`). |
| `.planning/todos/done/` | ✓ | ✓ | ✓ | Both Phase 27 todos (`2026-11-29-fix-routing-and-provider-endpoint-bugs.md` and `2026-11-29-fix-same-model-routed-effort-not-applied.md`) present in `.planning/todos/done/` and absent from `.planning/todos/pending/`. |

### Anti-Pattern, Debt-Marker & Repo Invariant Checks

- **Debt markers (`TBD|FIXME|XXX|TODO|HACK|PLACEHOLDER`):** `0` matches across all 15 modified implementation files (`grep -rn -E` returned `NONE`).
- **Upstream boundary (`D-24`):** `test -z "$(git diff ee42ea2 -- strands_code_agent/)"` exited `0` (empty diff).
- **DAG & complexity gates:** `lint-imports` (`Analyzed 77 files, 309 dependencies. Contracts: 5 kept, 0 broken.`), `xenon --max-absolute B strands_code_cli tests scripts` (`CC <= 10`, exit `0`).
- **Restricted-module hygiene & rig tests:** `tests/rig/ tests/cost/test_cost_context.py` (`153 passed, 2 warnings in 11.15s`, exit `0`).

---

## 5. Live Verification Command Outputs (Executed on `HEAD` `c11451d`)

- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q`
  → `2316 passed, 20 deselected, 1129 warnings in 70.80s (0:01:10)` (exit `0`)
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/rig/ tests/cost/test_cost_context.py -q`
  → `153 passed, 2 warnings in 11.15s` (exit `0`)
- `uv run --group dev ruff check strands_code_cli tests scripts`
  → `All checks passed!` (exit `0`)
- `uv run --group dev ruff format --check strands_code_cli tests scripts`
  → `186 files already formatted` (exit `0`)
- `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts`
  → exited `0` (`CC <= 10`)
- `uv run --group dev lint-imports`
  → `Analyzed 77 files, 309 dependencies. ... Contracts: 5 kept, 0 broken.` (exit `0`)
- `uv lock --check`
  → `Resolved 143 packages in 3ms` (exit `0`)
- `test -z "$(git diff ee42ea2 -- strands_code_agent/)"`
  → exited `0` (`D-24 CLEAN`)
- Live Python probes (`litellm_gateway_api_key`, `effective_api_mode_for`, `default_levels_for_model`, `_is_custom_openai_model`, `validate_routed_effort`)
  → `LIVE_PROBES_OK` (exit `0`)

---

_Verified: 2026-12-01T21:07:35Z_
_Verifier: gsd-verifier_
