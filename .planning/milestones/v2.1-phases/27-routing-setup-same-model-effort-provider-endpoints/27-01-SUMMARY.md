---
phase: 27-routing-setup-same-model-effort-provider-endpoints
plan: "01"
subsystem: model
tags: [litellm, openrouter, openai, anthropic, meta, discovery, capabilities, endpoints]
requires: []
provides:
  - "Provider-scoped `litellm_gateway_api_key(model_ref, env)` (`litellm/openrouter/...` -> `OPENROUTER_API_KEY` then `LITELLM_API_KEY`; other `litellm/...` -> `LITELLM_API_KEY` then `OPENROUTER_API_KEY`; never `OPENAI_API_KEY`; `'not-required'` when keyless) plus `anthropic_base_url()` and `meta_custom_base_url()` in `strands_code_cli/model/credentials.py` (`D-04`, `D-05`)"
  - "`effective_api_mode_for()` preserving `api_mode: chat` with `OPENAI_BASE_URL` across launch (`entry/main.py`), `/model` (`model/resolve.py`, `dispatch/model_picker.py`), and `subagent` (`loop/subagent.py`) (`D-04`)"
  - "`_validate_model_selection()` validating `/model <id>` via `resolve_harness_model()` with scoped `ProviderConfig` `base_url`/`api_mode` and `_UNSET` sentinel in `_resolve_meta_candidate()` (`D-04`)"
  - "`_ENV_BASE_URL_VARS['openrouter'] = 'LITELLM_BASE_URL'` in `entry/first_run.py`, strict `raw_match is None` defaulting in `model/model_capabilities.py`, and `_env_discovery_base_url()` + `_is_custom_openai_model()` in `model/discovery.py` (`D-05`)"
affects:
  - strands_code_cli/model/credentials.py
  - strands_code_cli/model/resolve.py
  - strands_code_cli/model/model_capabilities.py
  - strands_code_cli/model/discovery.py
  - strands_code_cli/dispatch/model_picker.py
  - strands_code_cli/entry/main.py
  - strands_code_cli/entry/first_run.py
  - strands_code_cli/loop/subagent.py
  - tests/model/test_model_switch.py
  - tests/model/test_model_capabilities.py
  - tests/entry/test_first_run.py
  - tests/entry/test_subagent.py
  - tests/dispatch/test_cli_entry.py
tech-stack:
  added: []
  patterns:
    - "All env-var endpoint/key lookups isolated inside `model/credentials.py` and `entry/first_run.py`, keeping restricted modules free of `os.environ` (`tests/cost/test_cost_context.py`)"
    - "Shared `effective_api_mode_for()` gating `api_mode` on scoped `base_url` or validated `OPENAI_BASE_URL` without leaking `chat` mode across providers"
key-files:
  created:
    - .planning/phases/27-routing-setup-same-model-effort-provider-endpoints/27-01-SUMMARY.md
  modified:
    - strands_code_cli/model/credentials.py
    - strands_code_cli/model/resolve.py
    - strands_code_cli/model/model_capabilities.py
    - strands_code_cli/model/discovery.py
    - strands_code_cli/dispatch/model_picker.py
    - strands_code_cli/entry/main.py
    - strands_code_cli/entry/first_run.py
    - strands_code_cli/loop/subagent.py
    - tests/model/test_model_switch.py
    - tests/model/test_model_capabilities.py
    - tests/entry/test_first_run.py
    - tests/entry/test_subagent.py
    - tests/dispatch/test_cli_entry.py
decisions:
  - "Extracted `_first_nonempty_key()`, `_validated_env_base_url()`, `_litellm_client_api_key()`, `_default_endpoint_api_key()`, `_apply_api_mode_metadata()`, `_validate_model_selection()`, `_env_discovery_base_url()`, and `_is_custom_openai_model()` so every modified function stays at `CC <= 10` (`xenon --max-absolute B`)"
  - "Accessed `model_switch.upstream_supports_meta()` via module reference `_model_switch.upstream_supports_meta()` in `strands_code_cli/model/resolve.py` so monkeypatches on `strands_code_cli.model.model_switch.upstream_supports_meta` (e.g., `test_model_dispatch_meta_invalid_value_and_upstream_auto_retire`) propagate cleanly through `resolve_harness_model()`"
  - "Passed normalized `model_ref` into `_configure_openai_or_meta_base_url()` so `litellm_gateway_api_key()` still sees the `litellm/openrouter/` prefix even when `configure_base_url_for_model()` runs before `_stamp_model_ref()`"
requirements-completed:
  - MODEL-10
status: complete
completed: "2026-12-01T20:49:50Z"
---

# Phase 27 Plan 01: Gateway Credentials, `api_mode: chat` + `OPENAI_BASE_URL`, `/model` Validation, `first_run`, Capabilities & Discovery Summary

Resolved all 6 `MODEL-10` provider-endpoint, gateway-credential, `/model` validation, `first_run`, capability-override `match`, and custom-endpoint discovery bugs across `model/*`, `entry/*`, `dispatch/model_picker.py`, and `loop/subagent.py` (`D-04`, `D-05`), with full regression test coverage.

## Summary of Changes
- **Provider-scoped `litellm/` gateway API keys (`D-04`, `T-27-01`):**
  - Added `_first_nonempty_key()`, `litellm_gateway_api_key()`, `_validated_env_base_url()`, `anthropic_base_url()`, and `meta_custom_base_url()` in [strands_code_cli/model/credentials.py](../../../strands_code_cli/model/credentials.py).
  - Wired `_litellm_client_api_key()` into `_default_endpoint_api_key()` / `_configure_openai_or_meta_base_url()` / `_build_openai_chat_model()` in [strands_code_cli/model/resolve.py](../../../strands_code_cli/model/resolve.py) and `litellm_gateway_api_key()` into `_build_chat_completions_adapter()` in [strands_code_cli/entry/main.py](../../../strands_code_cli/entry/main.py), ensuring `litellm/openrouter/...` checks `OPENROUTER_API_KEY` -> `LITELLM_API_KEY`, other `litellm/...` check `LITELLM_API_KEY` -> `OPENROUTER_API_KEY`, `OPENAI_API_KEY` is never forwarded, and keyless gateways fall back to `"not-required"`.
- **`api_mode: chat` + `OPENAI_BASE_URL` preservation & `/model` validation (`D-04`):**
  - Added `effective_api_mode_for()` in [strands_code_cli/model/resolve.py](../../../strands_code_cli/model/resolve.py) and wired it into `apply_switch()`, `_resolve_launch_model_config()` and `_apply_api_mode_metadata()` / `_apply_initial_endpoint_metadata()` in [strands_code_cli/entry/main.py](../../../strands_code_cli/entry/main.py), and `_resolve_spec_model()` in [strands_code_cli/loop/subagent.py](../../../strands_code_cli/loop/subagent.py).
  - Added `_UNSET` sentinel on `_resolve_meta_candidate()` and `_validate_model_selection()` in [strands_code_cli/dispatch/model_picker.py](../../../strands_code_cli/dispatch/model_picker.py) so `/model <id>` validates via `resolve_harness_model()` with scoped `ProviderConfig` `base_url` and `api_mode`.
- **`first_run`, `model_capabilities`, & `discovery` custom endpoints (`D-05`, `T-27-02`, `T-27-03`):**
  - Mapped `"openrouter": "LITELLM_BASE_URL"` in `_ENV_BASE_URL_VARS` in [strands_code_cli/entry/first_run.py](../../../strands_code_cli/entry/first_run.py) so keyless `--model litellm/openrouter/...` launches when `LITELLM_BASE_URL` is configured (and malformed `LITELLM_BASE_URL` fails fast with exit code 2).
  - Updated `_parse_match_fields()` in [strands_code_cli/model/model_capabilities.py](../../../strands_code_cli/model/model_capabilities.py) to default `match` to `{}` strictly when `raw_match is None`, rejecting falsy non-dict overrides (`[]`, `""`, `False`, `0`).
  - Added `_env_discovery_base_url()` (`openai`, `anthropic`, `meta`), `_CUSTOM_OPENAI_NON_CHAT_TOKENS`, and `_is_custom_openai_model()` in [strands_code_cli/model/discovery.py](../../../strands_code_cli/model/discovery.py) so custom `OPENAI_BASE_URL` endpoints preserve open-weight `-Instruct` chat models while filtering embeddings/media/unsafe IDs, and `_scoped_discovery_base_url()` honors `ANTHROPIC_BASE_URL` and `META_BASE_URL`.
- **Regression tests (`MODEL-10`):**
  - Updated `_boom(*_args, **_kwargs)` in `test_missing_sdk_names_the_extra` and added `TestModel10ProviderEndpointsAndDiscovery` in [tests/model/test_model_switch.py](../../../tests/model/test_model_switch.py).
  - Added `test_falsy_non_dict_match_values_ignored` in [tests/model/test_model_capabilities.py](../../../tests/model/test_model_capabilities.py), `test_keyless_litellm_openrouter_under_litellm_base_url` in [tests/entry/test_first_run.py](../../../tests/entry/test_first_run.py), `test_resolve_spec_model_preserves_chat_mode_under_openai_base_url` in [tests/entry/test_subagent.py](../../../tests/entry/test_subagent.py), and `TestModel10LaunchAndModelValidation` in [tests/dispatch/test_cli_entry.py](../../../tests/dispatch/test_cli_entry.py).

## Deviations from Plan
- **Module-attribute lookup for `upstream_supports_meta()` in `resolve.py` (`[Rule 1 - Bug]`):** Calling `upstream_supports_meta` via `_model_switch.upstream_supports_meta()` instead of a direct `from ... import upstream_supports_meta` binding in [strands_code_cli/model/resolve.py](../../../strands_code_cli/model/resolve.py) was required because `tests/dispatch/test_cli_entry.py::TestSdkHints::test_model_dispatch_meta_invalid_value_and_upstream_auto_retire` patches `strands_code_cli.model.model_switch.upstream_supports_meta`.
- **Passing `normalized` `model_ref` into `_configure_openai_or_meta_base_url()` (`[Rule 2 - Correctness]`):** `resolve_harness_model()` invokes `configure_base_url_for_model()` before `_stamp_model_ref()`, so forwarding `normalized` into `_default_endpoint_api_key()` ensures `litellm/openrouter/` precedence is preserved even before `_strands_model_ref` is stamped.

## Verification
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/model/test_model_switch.py tests/dispatch/test_cli_entry.py tests/entry/test_subagent.py -q` -> `255 passed, 15 warnings in 14.68s`
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/model/ tests/entry/ tests/dispatch/test_cli_entry.py tests/cost/test_cost_context.py -q` -> `455 passed, 21 warnings in 21.54s`
- `uv run --group dev ruff check strands_code_cli tests scripts` -> `All checks passed!`
- `uv run --group dev ruff format --check strands_code_cli tests scripts` -> `186 files already formatted`
- `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts` -> exited `0` (`CC <= 10`)
- `uv run --group dev lint-imports` -> `Analyzed 77 files, 309 dependencies.` / `Contracts: 5 kept, 0 broken.`
- `test -z "$(git diff ee42ea2 -- strands_code_agent/)"` -> exited `0` (`D-24` clean)

## Self-Check: PASSED
