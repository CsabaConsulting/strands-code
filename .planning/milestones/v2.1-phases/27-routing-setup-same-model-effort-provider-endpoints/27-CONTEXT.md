# Phase 27: Routing Setup, Same-Model Effort & Provider Endpoint Fixes - Context

**Gathered:** 2026-12-01
**Status:** Ready for planning
**Requirements:** `ROUTE-04`, `ROUTE-05`, `MODEL-10`
**Source Todos:** [.planning/todos/pending/2026-11-29-fix-routing-and-provider-endpoint-bugs.md](../../todos/pending/2026-11-29-fix-routing-and-provider-endpoint-bugs.md) (10 bugs: 4 HIGH, 2 MEDIUM, 4 LOW) + [.planning/todos/pending/2026-11-29-fix-same-model-routed-effort-not-applied.md](../../todos/pending/2026-11-29-fix-same-model-routed-effort-not-applied.md) (1 HIGH bug)

<domain>
## Phase Boundary

Resolve all **11** verified routing setup, same-model routed effort, validation, engine-chain, and custom provider endpoint bugs in `strands_code_cli/`:

1. Apply same-model routed effort live to `agent.model` (`_route_pre_turn`) and `/btw` side spawns (`_apply_side_pick`), and enforce `validate_routed_effort()` unconditionally on picked effort (`ROUTE-04`).
2. Populate auto-derived default `levels` and harness-resolvable `litellm/openrouter/` IDs for OpenRouter catalog picks in `/route setup` (`ROUTE-05`).
3. Reject missing/empty `levels`, unresolvable candidate providers, and duplicate candidate IDs / duplicate `levels` in `/route validate`, while order-preservingly deduplicating hand-edited duplicates in `load_strategy()` (`ROUTE-05`).
4. Skip `_openrouter_attempt` cleanly (return `None`) when `OPENROUTER_API_KEY` is unset, and guard `and engine.decision_model` in `chain_skip_notes()` (`ROUTE-05`).
5. Explicitly pass provider-scoped `client_args["api_key"]` (or `"not-required"` when keyless) for `litellm/` custom `base_url` gateways without leaking `OPENAI_API_KEY` (`MODEL-10`).
6. Preserve `api_mode: chat` when `OPENAI_BASE_URL` env var supplies the endpoint across launch, `/model`, `/btw`, routing, and `subagent` (`MODEL-10`).
7. Validate `/model <id>` via `resolve_harness_model()` with scoped `ProviderConfig` `base_url`/`api_mode`, honor `LITELLM_BASE_URL` for `litellm/openrouter/...` in `entry/first_run.py`, reject falsy non-dict `match` values in `model_capabilities.py`, and list non-OpenAI chat models on custom `openai` `base_url` plus `ANTHROPIC_BASE_URL`/`META_BASE_URL` env fallbacks in `discovery.py` (`MODEL-10`).

vSR-inspired enhancements (`ROUTE-06`..`ROUTE-10`: declarative capability consolidation, modality/context pre-filtering, SAAR prefix-cache economics, escalation metadata, and 1-RTT routing) remain deferred to Phases 28–29.
</domain>

<decisions>
## Implementation Decisions

### `D-01` (`ROUTE-04`) — Live Same-Model Routed Effort Application & Unconditional Effort Validation
- Track `current_effort` across [strands_code_cli/loop/core.py](../../../strands_code_cli/loop/core.py) (initialized `None`, reset on explicit `/model` switches) and [strands_code_cli/loop/routing_hook.py](../../../strands_code_cli/loop/routing_hook.py) (`_route_pre_turn`, `_apply_routed_pick`, `_apply_side_pick`).
- In `_route_pre_turn()`, when `pick.model == current_model` and `pick.effort != current_effort`: validate `pick.effort` via `_validate_effort_for_pick()`, re-resolve `agent.model` via an effort-only path (`apply_switch(..., effort=pick.effort)` without cross-model history conversion or `RichHistory` stashing churn), and update `current_effort` (holding cleanly if validation/resolve fails).
- In `_apply_side_pick()` (`/btw` side spawns), when `pick.model == current_model` and `pick.effort != current_effort`: validate `pick.effort` and resolve `kwargs["model"]` + set `kwargs["effort"] = pick.effort` (holding silently on the live model if validation/resolve fails).
- In [strands_code_cli/routing/core.py](../../../strands_code_cli/routing/core.py) (`_decide_single_candidate` [L541, L579](../../../strands_code_cli/routing/core.py#L541), `_evaluate_model_answer` [L713](../../../strands_code_cli/routing/core.py#L713)): run `validate_routed_effort()` unconditionally on picked effort (remove `only.id != current_model` and `model_id != current_model` bypasses).

### `D-02` (`ROUTE-05`, Bugs #1, #2, #8) — `/route setup` Auto-Derived `levels`, `litellm/openrouter/` Prefixing & Strict `/route validate` + Loader Deduplication
- In [strands_code_cli/dispatch/route_setup.py](../../../strands_code_cli/dispatch/route_setup.py):
  - Prefix live OpenRouter catalog candidate selections with `litellm/openrouter/` (unless already prefixed with `litellm/openrouter/`), leaving offline manually typed IDs untouched.
  - Auto-derive `levels` per candidate without extra interactive prompts by filtering `("low", "medium", "high")` against supported reasoning efforts for that model, or `["off"]` when non-reasoning, and persist each candidate as `{"id": candidate_id, "levels": levels}` in `_setup_finalize()`.
- In [strands_code_cli/routing/validate.py](../../../strands_code_cli/routing/validate.py) (`_validate_candidates`):
  - Mark candidates `INVALID` (with actionable `fix:` lines) when `levels` is missing or empty, when the candidate provider cannot resolve in harness/Meta adapters, or when duplicate candidate IDs or duplicate `levels` entries exist.
- In [strands_code_cli/routing/strategy.py](../../../strands_code_cli/routing/strategy.py) (`_parse_candidate` / `load_strategy`):
  - Deduplicate candidate IDs and per-candidate `levels` order-preservingly (keeping first occurrence with a logged warning) so hand-edited strategies never collapse to invalid 1-choice questions in [questions.py](../../../strands_code_cli/routing/questions.py).

### `D-03` (`ROUTE-05`, Bug #5) — `_openrouter_attempt` Keyless Skip & `chain_skip_notes` Parity
- In [strands_code_cli/routing/core.py](../../../strands_code_cli/routing/core.py#L254-L263) (`_openrouter_attempt`): return `None` when `read_env_api_key("OPENROUTER_API_KEY")` is unset (matching `_typesafe_attempt` [L288-289](../../../strands_code_cli/routing/core.py#L288-L289) and `_decisions_api_attempt` [L306-307](../../../strands_code_cli/routing/core.py#L306-L307)) so earlier engine failures (e.g., `"local unready"`, `"native 503"`) are never overwritten with `"openrouter failed"`.
- In [strands_code_cli/routing/strategy.py](../../../strands_code_cli/routing/strategy.py#L501-L502) (`chain_skip_notes`): guard `and engine.decision_model` (matching `native`'s `and engine.native_model` on [L495](../../../strands_code_cli/routing/strategy.py#L495)).

### `D-04` (`MODEL-10`, Bugs #3, #4, #6) — `litellm/` Gateway API Key Precedence, `api_mode: chat` + `OPENAI_BASE_URL` Across All 5 Call Sites & `/model` Validation
- Add a provider-scoped helper in [strands_code_cli/model/credentials.py](../../../strands_code_cli/model/credentials.py) (`litellm_gateway_api_key(model_ref)`):
  - For `litellm/openrouter/...`: check `OPENROUTER_API_KEY`, then `LITELLM_API_KEY`.
  - For all other `litellm/...`: check `LITELLM_API_KEY`, then `OPENROUTER_API_KEY`.
  - Never silently fall through to `OPENAI_API_KEY`; return `None` when keyless so callers set `client_args["api_key"] = "not-required"`.
  - Apply consistently in [strands_code_cli/model/resolve.py](../../../strands_code_cli/model/resolve.py#L351-L420) (`_build_openai_chat_model`, `_configure_openai_or_meta_base_url`) and [strands_code_cli/entry/main.py](../../../strands_code_cli/entry/main.py#L120-L137) (`_build_chat_completions_adapter`).
- Preserve `api_mode` whenever `provider == "openai"` and `OPENAI_BASE_URL` supplies the endpoint (without `config.base_url`) across all **5** call sites:
  1. Launch (`entry/main.py:_resolve_launch_model_config`, `_apply_initial_endpoint_metadata`)
  2. `/model` switch (`model/resolve.py:apply_switch`)
  3. `/btw` side spawn (`loop/routing_hook.py:_resolve_side_routed_model`)
  4. `subagent` (`loop/subagent.py:_resolve_spec_model`)
  5. Routed main switch / same-model effort switch (`model/resolve.py:apply_switch`)
  via a shared helper keeping `entry/main.py`, `model/resolve.py`, and `loop/*` free of direct `os.environ` references.
- Update [strands_code_cli/dispatch/model_picker.py](../../../strands_code_cli/dispatch/model_picker.py#L298-L307) (`_model_message`) to validate `/model <id>` via `resolve_harness_model()` with scoped `ProviderConfig` `base_url` and `api_mode`.

### `D-05` (`MODEL-10`, Bugs #7, #9, #10) — `first_run` `LITELLM_BASE_URL`, `model_capabilities` Match Guard & `discovery` Custom Endpoints
- In [strands_code_cli/entry/first_run.py](../../../strands_code_cli/entry/first_run.py#L101-L165): map `"openrouter": "LITELLM_BASE_URL"` in `_ENV_BASE_URL_VARS` (and/or honor `LITELLM_BASE_URL` for `litellm/`-prefixed specs before unwrapping) so keyless `--model litellm/openrouter/...` launches cleanly when `LITELLM_BASE_URL` is configured.
- In [strands_code_cli/model/model_capabilities.py](../../../strands_code_cli/model/model_capabilities.py#L92-L97) (`_parse_match_fields`): replace `entry.get("match") or {}` with `raw_match = entry.get("match"); match = {} if raw_match is None else raw_match` so falsy non-dict values (`[]`, `""`, `False`, `0`) are ignored with a warning rather than becoming global wildcards.
- In [strands_code_cli/model/discovery.py](../../../strands_code_cli/model/discovery.py#L282-L335):
  - Update `_scoped_discovery_base_url()` to fall back to `ANTHROPIC_BASE_URL` and `META_BASE_URL` (excluding `META_DEFAULT_BASE_URL`) alongside `OPENAI_BASE_URL` via helpers in [strands_code_cli/model/credentials.py](../../../strands_code_cli/model/credentials.py) (keeping `discovery.py` free of `os.environ`).
  - Update `_discover_openai_models()` so when `custom_url` is set, arbitrary server model IDs (e.g., `Qwen/...`, `meta-llama/...`) are preserved cleanly (filtering obvious non-chat artifacts if appropriate) rather than dropped by OpenAI-prefix `_is_openai_chat_model()`.

### Agent's Discretion
- Exact helper factoring and restricted-module placement (e.g., env-reading helpers in `model/credentials.py` vs pure helpers in `model/resolve.py` / `model/model_switch.py`), provided every modified function maintains `CC <= 10`, respects the 7-layer DAG (`lint-imports` 5/5), and passes `tests/cost/test_cost_context.py`.
</decisions>

<specifics>
## Specifics & Hygiene Gates

- Maintain `D-24`: zero modifications to `strands_code_agent/`.
- **Restricted-module hygiene (`tests/cost/test_cost_context.py`):** Zero `os.environ` / `os.getenv` tokens and zero unnegated `"budget"`, `"enforce"`, `"quota"`, or `"halt"` substrings across `entry/main.py`, `cost/cost_context.py`, `model/{model_switch,history,discovery,resolve}.py`, `dispatch/`, and `loop/`. Route all new env lookups cleanly through [model/credentials.py](../../../strands_code_cli/model/credentials.py) or [entry/first_run.py](../../../strands_code_cli/entry/first_run.py) (use `"thinking ceiling"` / `"thinking limit"` etc. in comments/docstrings rather than `"budget"`).
- Static & runtime CI gates: `uv run pytest`, `uv run pytest tests/rig/`, `uv run --group dev ruff check`, `uv run --group dev ruff format --check`, `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts` (`CC <= 10`), `uv run --group dev lint-imports` (`5/5`), and `uv lock --check`.
- Sync user documentation (`docs/ROUTING.md` and/or `docs/QUICKSTART.md`) where Phase 27 changes user-facing behavior (`/route setup` `levels` + `litellm/openrouter/`, same-model effort application, custom OpenAI/LiteLLM discovery & `OPENAI_BASE_URL` `api_mode: chat`).
- Archive both Phase 27 todos ([fix-routing-and-provider-endpoint-bugs.md](../../todos/pending/2026-11-29-fix-routing-and-provider-endpoint-bugs.md) and [fix-same-model-routed-effort-not-applied.md](../../todos/pending/2026-11-29-fix-same-model-routed-effort-not-applied.md)) to `.planning/todos/done/` upon completion.
</specifics>

<canonical_refs>
## Canonical References

- [strands_code_cli/loop/core.py](../../../strands_code_cli/loop/core.py) & [strands_code_cli/loop/routing_hook.py](../../../strands_code_cli/loop/routing_hook.py) — `current_effort` tracking, `_route_pre_turn`, `_apply_routed_pick`, `_apply_side_pick`, `_resolve_side_routed_model`
- [strands_code_cli/routing/core.py](../../../strands_code_cli/routing/core.py), [strategy.py](../../../strands_code_cli/routing/strategy.py), [validate.py](../../../strands_code_cli/routing/validate.py), & [questions.py](../../../strands_code_cli/routing/questions.py) — `_openrouter_attempt`, unconditional `validate_routed_effort()`, `chain_skip_notes`, candidate/level validation & deduplication
- [strands_code_cli/dispatch/route_setup.py](../../../strands_code_cli/dispatch/route_setup.py) & [model_picker.py](../../../strands_code_cli/dispatch/model_picker.py) — `/route setup` `levels` + `litellm/openrouter/` prefixing, `/model` validation via `resolve_harness_model()`
- [strands_code_cli/model/credentials.py](../../../strands_code_cli/model/credentials.py), [resolve.py](../../../strands_code_cli/model/resolve.py), [model_capabilities.py](../../../strands_code_cli/model/model_capabilities.py), [discovery.py](../../../strands_code_cli/model/discovery.py), & [model_switch.py](../../../strands_code_cli/model/model_switch.py) — Gateway API keys, `api_mode: chat` preservation, `match` validation, custom endpoint discovery
- [strands_code_cli/entry/main.py](../../../strands_code_cli/entry/main.py), [first_run.py](../../../strands_code_cli/entry/first_run.py), & [strands_code_cli/loop/subagent.py](../../../strands_code_cli/loop/subagent.py) — Launch & subagent endpoint/credential handling
- [.planning/todos/pending/2026-11-29-fix-routing-and-provider-endpoint-bugs.md](../../todos/pending/2026-11-29-fix-routing-and-provider-endpoint-bugs.md) & [.planning/todos/pending/2026-11-29-fix-same-model-routed-effort-not-applied.md](../../todos/pending/2026-11-29-fix-same-model-routed-effort-not-applied.md) — Verified Phase 27 audit findings (11 bugs)
- [.planning/INVARIANTS.md](../../INVARIANTS.md) — Cross-cutting checklists, horizontal backport rule, `D-24`, restricted-module hygiene, and UAT adversarial pre-check rules
</canonical_refs>

<deferred>
## Deferred Ideas

- vSR-inspired declarative capability consolidation (`ROUTE-06`) and modality/context pre-filtering (`ROUTE-07`) — Phase 28.
- vSR-inspired SAAR prefix-cache economics (`ROUTE-08`), multi-turn escalation metadata (`ROUTE-09`), and 1-RTT joint routing (`ROUTE-10`) — Phase 29.
- Upgrading `pydantic-monty` (`0.0.23 -> 1.7.0+`) — blocked until `strands-harness` lifts its pre-1.0 exact pin.
</deferred>
