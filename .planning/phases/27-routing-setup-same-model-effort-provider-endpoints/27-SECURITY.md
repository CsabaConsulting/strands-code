---
phase: 27-routing-setup-same-model-effort-provider-endpoints
audited: 2026-12-01T22:06:00Z
head: 71b705e
asvs_level: 1
threats_total: 9
threats_closed: 9
threats_open: 0
status: secured
---

# Phase 27 Security Audit (`27-SECURITY.md`)

**Phase:** 27 — Routing Setup, Same-Model Effort & Provider Endpoints
**Audited on `HEAD`:** `71b705e` (`71b705e6e9e87116bba79f4747ac2456b5e8532c`)
**ASVS Level:** 1 (`block_on: high`)
**Status:** **SECURED** (`9/9` STRIDE threats closed, `0` blocking open threats, pre-UAT hardening `d63fdab` verified)

---

## 1. ASVS Level 1 Verification Summary

| Check Area | Scope & Boundary | Result | Live Code Evidence |
|---|---|---|---|
| **Credential Isolation & Precedence (`T-27-01`)** | `litellm/` custom `base_url` gateways must never forward `OPENAI_API_KEY` and must default to `"not-required"` when keyless | ✓ PASS | `strands_code_cli/model/credentials.py:78-100` (`_first_nonempty_key`, `litellm_gateway_api_key`), `strands_code_cli/model/resolve.py:355-407,451-467,576-580,662-696` (`_litellm_client_api_key`, `_default_endpoint_api_key`, `_configure_openai_or_meta_base_url`, `_build_openai_chat_model`, `resolve_harness_model`, `_custom_web_fetch_model`), `strands_code_cli/entry/main.py:121-137` (`_build_chat_completions_adapter`). |
| **Input & Schema Validation (`T-27-02`, `T-27-04`, `T-27-05`, `d63fdab`)** | Malformed `model-capabilities.yaml` `match`, unsafe/incomplete candidate IDs, missing/duplicate `levels`, unknown providers | ✓ PASS | `strands_code_cli/model/model_capabilities.py:92-115` (`raw_match is None` strict default); `strands_code_cli/routing/strategy.py:169-223,324-343` (`_candidate_id_skip_reason` -> `valid_model_id()`, `_dedupe_levels`, `_parse_candidates_list`); `strands_code_cli/routing/validate.py:273-333,367` (`_validate_candidate_levels`, `_has_empty_model_tail`, `_validate_candidate_provider_and_dup`, `sanitize_display()`); `strands_code_cli/model/provider_id.py:5-16` (`KNOWN_PROVIDERS`); `strands_code_cli/dispatch/route_setup.py:556-563,587-604` (`_prefix_openrouter_candidates`). |
| **URL, Endpoint & Discovery Hygiene (`T-27-03`, `T-27-06`, `T-27-08`)** | Env base URL validation, OpenAI `api_mode: chat` scoping, discovery filtering, keyless OpenRouter engine skip | ✓ PASS | `strands_code_cli/model/credentials.py:108-136` (`_validated_env_base_url` -> `_validate_base_url`), `strands_code_cli/entry/first_run.py:101-126` (`_env_custom_base_url`), `strands_code_cli/model/discovery.py:86-88,291-315,337-365` (`_is_custom_openai_model` + `has_unsafe_chars`), `strands_code_cli/model/resolve.py:360-375` (`effective_api_mode_for` across all 5 active sites: `entry/main.py:212,400`, `model/resolve.py:794`, `dispatch/model_picker.py:311`, `loop/subagent.py:117`, `loop/routing_hook.py:237`), `strands_code_cli/routing/core.py:254-265` (`_openrouter_attempt` -> `read_env_api_key`), `strands_code_cli/routing/strategy.py:527-532` (`chain_skip_notes` `decision_model` guard). |
| **Fail-Closed Effort Gate (`T-27-07`)** | Unconditional routed effort enforcement on `current_model` and `/btw` | ✓ PASS | `strands_code_cli/routing/core.py:543,579,711` (`validate_routed_effort`), `strands_code_cli/loop/routing_hook.py:351-390,419-463,519,533-572` (`_apply_same_model_effort`, `_apply_side_pick`, `_apply_pick_for_turn`), `strands_code_cli/loop/core.py:1201` (`_set_active_effort(agent, None)` on `/model`). |
| **Architectural & Upstream Boundaries (`T-27-09`)** | Restricted-module hygiene, 7-layer DAG, complexity ceiling, `D-24` | ✓ PASS | `tests/cost/test_cost_context.py`, `lint-imports` (`5 kept, 0 broken`), `xenon --max-absolute B`, `git diff ee42ea2 -- strands_code_agent/` empty. |

---

## 2. STRIDE Threat Verification Register

| Threat ID | Category | Component | Severity | Disposition | Status | Evidence on `HEAD` (`71b705e`) |
|---|---|---|---|---|---|---|
| `T-27-01` | Information Disclosure (Wrong-Vendor Key Leak) | `model/credentials.py`, `model/resolve.py`, `entry/main.py` | high | mitigate | **CLOSED** | `litellm_gateway_api_key()` (`credentials.py:90-100`) checks `OPENROUTER_API_KEY` -> `LITELLM_API_KEY` for `litellm/openrouter/...` and `LITELLM_API_KEY` -> `OPENROUTER_API_KEY` for other `litellm/...`, strips whitespace-only keys via `_first_nonempty_key()` (`credentials.py:78-87`), never reads `OPENAI_API_KEY`, and falls back to `"not-required"` across `resolve.py:355-407,458-466` and `entry/main.py:131-134`. |
| `T-27-02` | Tampering / Policy Bypass (Wildcard Override Escalation) | `model/model_capabilities.py:_parse_match_fields` | medium | mitigate | **CLOSED** | `model_capabilities.py:94-98` assigns `match = {} if raw_match is None else raw_match` so `[]`, `""`, `False`, and `0` fail `isinstance(match, dict)` instead of expanding into global `{}` wildcards. |
| `T-27-03` | Architectural / Boundary Violation | `entry/main.py`, `model/{resolve,discovery}.py`, `dispatch/model_picker.py`, `loop/subagent.py` | low | mitigate | **CLOSED** | Env lookups stay inside `model/credentials.py` and `entry/first_run.py`, all custom URLs pass `_validate_base_url()`, `_is_custom_openai_model()` (`discovery.py:291-299`) enforces `has_unsafe_chars` and `_CUSTOM_OPENAI_NON_CHAT_TOKENS`, and `tests/cost/test_cost_context.py` + `lint-imports` (`5/5`) pass. |
| `T-27-04` | Tampering / Misrouting (Wrong-Vendor Endpoint) + `d63fdab` | `dispatch/route_setup.py`, `routing/{validate,strategy}.py`, `model/provider_id.py` | medium | mitigate | **CLOSED** | Live OpenRouter catalog picks prefix with `litellm/openrouter/` (`route_setup.py:556-563,593-594`); `validate.py:296-333` rejects providers outside `KNOWN_PROVIDERS` and empty multi-segment tails via `_has_empty_model_tail()` while sanitizing displayed IDs/levels via `sanitize_display()`; `strategy.py:169-175` enforces `valid_model_id()` in `_candidate_id_skip_reason()`. |
| `T-27-05` | Denial of Service / Broken Invariant (1-Choice Floor Collapse) | `routing/strategy.py`, `routing/validate.py` | medium | mitigate | **CLOSED** | `validate.py:273-316` fails `/route validate` on missing/empty `levels`, duplicate `levels` (including YAML `true`/`false`), and duplicate candidate IDs; `strategy.py:199-223,324-343` deduplicates order-preservingly with warnings. |
| `T-27-06` | Architectural / Restricted-Module Drift | `dispatch/route_setup.py`, `routing/{core,strategy}.py` | low | mitigate | **CLOSED** | Zero `os.environ`/`os.getenv` tokens in `dispatch/route_setup.py`; `_openrouter_attempt()` (`routing/core.py:254-265`) returns `None` when `read_env_api_key("OPENROUTER_API_KEY")` is unset/invalid; `chain_skip_notes()` (`routing/strategy.py:527-532`) guards `and engine.decision_model`. |
| `T-27-07` | Denial of Service (Unsupported Effort / Provider 400) | `routing/core.py`, `loop/{routing_hook,core}.py` | high | mitigate | **CLOSED** | `validate_routed_effort()` runs unconditionally across all 3 `decide()` paths (`routing/core.py:543,579,711`), `_apply_same_model_effort()` (`loop/routing_hook.py:419-463`), and `/btw` `_apply_side_pick()` (`loop/routing_hook.py:351-390`); `/model` clears `_active_effort` via `_set_active_effort(agent, None)` (`loop/core.py:1201`). |
| `T-27-08` | Information Disclosure / Endpoint Mismatch | `loop/routing_hook.py`, `entry/main.py`, `model/resolve.py`, `dispatch/model_picker.py`, `loop/subagent.py` | medium | mitigate | **CLOSED** | `effective_api_mode_for()` (`resolve.py:360-375`) preserves `api_mode: chat` under validated `OPENAI_BASE_URL` across all 5 active sites (`entry/main.py:212,400`, `resolve.py:794`, `model_picker.py:311`, `subagent.py:117`, `routing_hook.py:237`) without leaking to non-OpenAI providers. |
| `T-27-09` | Architectural / Upstream Boundary Drift | `loop/*`, `routing/core.py`, `strands_code_agent/` | low | mitigate | **CLOSED** | `tests/cost/test_cost_context.py`, `lint-imports` (`5/5`), `xenon --max-absolute B`, and `git diff ee42ea2 -- strands_code_agent/` empty (`D-24`) all pass. |

---

## 3. Unregistered Threat Flags & Residual Observations

- **Unregistered `## Threat Flags`:** None across `27-01-SUMMARY.md`, `27-02-SUMMARY.md`, and `27-03-SUMMARY.md`.
- **Non-blocking defense-in-depth notes:**
  1. `strands_code_cli/model/credentials.py:78-87`: `_first_nonempty_key()` strips whitespace (`"   "` -> `None`) but does not apply `has_unsafe_chars()` like `routing/transports.py:read_env_api_key()`. Env vars reside in the user process trust boundary and `httpx` blocks CRLF header injection; `T-27-01` (wrong-vendor key leak) remains closed.
  2. `strands_code_cli/routing/validate.py:87-102` (pre-existing): `_candidate_fix()` interpolates `reason` directly for `"unknown keys: ..."` / `"unknown benchmark keys: ..."`; all Phase 27 / `d63fdab` candidate ID and `levels` outputs in `validate.py` are sanitized via `sanitize_display()`.

---

## 4. Verification Command Outputs (Executed on `HEAD` `71b705e`)

- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/cost/test_cost_context.py tests/routing/ tests/model/ tests/entry/ tests/dispatch/test_cli_entry.py tests/dispatch/test_router_setup.py tests/loop/test_loop_routing.py tests/loop/test_btw.py -q`
  -> `1015 passed, 7 deselected, 21 warnings in 30.38s` (exit `0`)
- `uv run --group dev lint-imports`
  -> `Analyzed 77 files, 309 dependencies.` / `Contracts: 5 kept, 0 broken.` (exit `0`)
- `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts`
  -> exited `0` (`CC <= 10`)
- `uv run --group dev ruff check strands_code_cli tests scripts`
  -> `All checks passed!` (exit `0`)
- `uv run --group dev ruff format --check strands_code_cli tests scripts`
  -> `186 files already formatted` (exit `0`)
- `git diff ee42ea2 -- strands_code_agent/`
  -> empty (`D24_CLEAN`, exit `0`)
- `git status --short`
  -> empty (exit `0`)
