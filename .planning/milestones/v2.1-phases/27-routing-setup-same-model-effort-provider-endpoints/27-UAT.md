---
status: complete
phase: 27-routing-setup-same-model-effort-provider-endpoints
source:
  - 27-01-SUMMARY.md
  - 27-02-SUMMARY.md
  - 27-03-SUMMARY.md
started: 2026-12-01T21:11:00Z
updated: 2026-12-01T22:01:00Z
completed: 2026-12-01
head: d63fdab
passed: 4
failed: 0
skipped: 0
total: 4
---

## Current Test

[testing complete]

## Tests

### 1. Live Same-Model Routed Effort, Unconditional Effort Validation & `/btw` Side Effort (`ROUTE-04`, `D-01`)
expected: `validate_routed_effort()` runs unconditionally across single-candidate 1-level, single-candidate multi-level, and multi-candidate `decide()` paths even when `choice == current_model`; `_route_pre_turn()` applies same-model effort shifts (`pick.effort != _active_effort`) via effort-only `apply_switch(agent, pick.model, pick.model, effort=pick.effort)` without calling `convert_history()` or `RichHistory.save()`, skips re-resolving on cached unchanged effort, and holds on resolve failure; `/btw` `_apply_side_pick()` rebuilds `kwargs["model"]` when side effort differs from parent `_active_effort` and skips `resolve_harness_model()` when unchanged; explicit `/model` switches reset `_active_effort` to `None` (while failed `/model` switches preserve it).
result: pass
evidence: Pre-check live on HEAD `552d59d` — real `AnthropicModel` (`claude-haiku-4-5-20251001`) shifted `budget_tokens` `2048 -> 16384 -> off` and real `OpenAIResponsesModel` (`gpt-5.2`) shifted `reasoning.effort` `low -> high -> none`; all 3 `decide()` paths rejected unsupported effort on `current_model=NOVA_MICRO` (`'unsupported' in detail`); `_apply_pick_for_turn()` shifted `low -> high` without calling `convert_history()` or `RichHistory.save()`, skipped resolve on repeated `high`, and held cleanly with `_active_effort` untouched on injected `apply_switch` error; real `build_btw_agent()` rebuilt with `budget_tokens=16384` when side effort changed to `high`, skipped `resolve_harness_model()` when side effort matched parent `"low"`, and recorded `held=True` on unsupported `"max"`; failed `/model` switch kept `_active_effort="high"` while succeeded switch reset `_active_effort=None`; `OPENAI_BASE_URL` + `_api_mode="chat"` stayed `OpenAIModel` across same-model effort shifts. Adversarial pre-check gaps: None.

### 2. `/route setup` Auto-Derived `levels` & `litellm/openrouter/` Prefixing, Strict `/route validate` & Duplicate Deduplication (`ROUTE-05`, `D-02`)
expected: `/route setup` prefixes live OpenRouter catalog picks with `litellm/openrouter/` (leaving manual offline IDs untouched) and emits `default_levels_for_model()` (`["low", "medium", "high"]` for reasoning models, `["off"]` for non-reasoning / `litellm/`) so generated configs pass `/route validate`; `/route validate` fails closed (`INVALID` + `fix:` lines) on missing/empty `levels`, unresolvable providers (`KNOWN_PROVIDERS`), empty provider tails, duplicate IDs, and duplicate `levels` (including YAML `true`/`false`); `load_strategy()` order-preservingly deduplicates duplicate candidate IDs and duplicate `levels` with warnings.
result: pass
evidence: Pre-check re-run on HEAD `d63fdab` after fix — `default_levels_for_model()` returned `['low', 'medium', 'high']` for `anthropic/claude-sonnet-4-6` and `openai/gpt-5.2`, and `['off']` for `bedrock/amazon.nova-micro-v1:0` and `litellm/openrouter/anthropic/claude-sonnet-4.6`; `_prefix_openrouter_candidates()` prefixed catalog picks with `litellm/openrouter/` without double-prefixing; `_setup_finalize()` -> `validate_strategy()` passed (`valid=True`) and `load_strategy()` loaded `['off']` and `['low', 'medium', 'high']`; `validate_strategy()` rejected `deepseek/deepseek-chat`, `UPPER/model`, `openai/`, `anthropic/`, `litellm/`, `litellm/openrouter/`, `litellm/bedrock/`, `litellm//foo`, `"litellm/openrouter/   "`, `"deepseek/\u001b[31mchat"`, `"anthropic/claude\u001b]52;c;x\u0007"`, duplicate candidate IDs, duplicate `[low, high, low]`, and YAML `[on, true]` with `sanitize_display()` (zero raw `\x1b`/`\x07`); `load_strategy()` skipped unsafe IDs cleanly and deduplicated candidates/`levels` order-preservingly. Adversarial pre-check gaps: None (both earlier gaps resolved in `d63fdab`).

### 3. OpenRouter Engine Keyless Skip & `chain_skip_notes` `decision_model` Guard (`ROUTE-05`, `D-03`)
expected: `_openrouter_attempt()` returns `None` when `OPENROUTER_API_KEY` is unset so prior engine failure diagnostics (e.g., `"local unready"` or `"native 503"`) are preserved instead of overwritten by `"openrouter failed"`, while a single-engine `openrouter` chain still reports `"openrouter failed"`; `chain_skip_notes()` guards `and engine.decision_model` before warning about missing `OPENROUTER_API_KEY`.
result: pass
evidence: Pre-check live on HEAD `d63fdab` — across `OPENROUTER_API_KEY` unset, `""`, `"   "`, and control-char `"sk-bad\x1b[31m"`, `_openrouter_attempt()` returned `None` with zero `decide_via_openrouter` calls; `[native, openrouter]` preserved `("native", "native 503")` across both multi-candidate `decide()` and single-candidate `_decide_effort()`; `[local(unready), openrouter]` preserved `("local", "local unready (daemon version or tag not ready)")`; `[openrouter]`-only still reported `("openrouter", "openrouter failed")`; `chain_skip_notes()` returned `[]` when `decision_model=None` (matching `native` with `native_model=None`) or when `OPENROUTER_API_KEY` was valid, and emitted `"openrouter engine skipped: OPENROUTER_API_KEY not set"` when `decision_model` was configured without a valid key. Adversarial pre-check gaps: None.

### 4. `litellm/` Gateway API Keys, `OPENAI_BASE_URL` + `api_mode: chat` (All 5 Sites), `/model` Validation, `first_run`, Capabilities & Custom Discovery (`MODEL-10`, `D-04`, `D-05`)
expected: `litellm/` custom `base_url` forwards provider-scoped `OPENROUTER_API_KEY`/`LITELLM_API_KEY` (never `OPENAI_API_KEY`, defaulting `"not-required"` when keyless) across `model/resolve.py` and `entry/main.py`; `effective_api_mode_for()` preserves `api_mode: chat` under `OPENAI_BASE_URL` (with `config.base_url=None`) across launch, `/model`, `/btw`, routing, and `subagent`; `/model <id>` validates via `resolve_harness_model()`; `entry/first_run.py` accepts keyless `--model litellm/openrouter/...` with `LITELLM_BASE_URL`; `model_capabilities.py` ignores falsy non-dict `match` values (`[]`, `""`, `False`, `0`); `discovery.py` preserves open-weight `-Instruct` chat models (while dropping embeddings/tts/unsafe chars) on custom `openai` `base_url` and honors `ANTHROPIC_BASE_URL`/`META_BASE_URL`.
result: pass
evidence: Pre-check live on HEAD `d63fdab` — `litellm_gateway_api_key()` honored provider-scoped order (`litellm/openrouter/...` -> `OPENROUTER_API_KEY` then `LITELLM_API_KEY` including whitespace skip; other `litellm/...` -> `LITELLM_API_KEY` then `OPENROUTER_API_KEY`; never `OPENAI_API_KEY`), with `"not-required"` fallback verified across `resolve_harness_model()`, `configure_base_url_for_model()`, and `entry/main.py:model_for_config()`. Under `OPENAI_BASE_URL` + `api_mode="chat"` (`config.base_url=None`), `OpenAIModel` was built across all 5 active sites (`_resolve_launch_model_config`/`model_for_config`/`_apply_initial_endpoint_metadata`, `apply_switch`, `_validate_model_selection`, `subagent._resolve_spec_model`, and `/btw` `_resolve_side_routed_model`), while `effective_api_mode_for()` returned `None` for Anthropic and rejected `ftp://evil.example/v1`. `/model litellm/model-b` under custom `base_url` returned `('model', 'litellm/model-b')` via `resolve_harness_model()`. `first_run.preflight_credentials()` accepted keyless `litellm/openrouter/...` under `LITELLM_BASE_URL` and exited `2` on `ftp://bad.example/v1`. `load_capability_overrides()` rejected `match: []`, `""`, `false`, `0` (`len==0`) while keeping `match: null` and dict `match`. `_is_custom_openai_model()` kept `-Instruct` chat IDs (`Qwen2.5-Coder-32B-Instruct`, `Llama-3.3-70B-Instruct`, `deepseek-r1`), rejected non-chat tokens/ANSI/whitespace, and `_scoped_discovery_base_url()` honored `ANTHROPIC_BASE_URL` and custom `META_BASE_URL` (returning `None` for `META_DEFAULT_BASE_URL`). Adversarial pre-check gaps: None.

## Summary

total: 4
passed: 4
issues: 0
pending: 0
skipped: 0

## Gaps

- Resolved pre-UAT via `d63fdab` (`strands_code_cli/routing/strategy.py`, `strands_code_cli/routing/validate.py`, `tests/routing/test_routing_strategy.py`) after the Test 2 Adversarial Pre-Check Loop caught:
  1. Unsanitized ANSI/control/whitespace candidate IDs (`_candidate_id_skip_reason()` now enforces `valid_model_id()` and `validate.py` sanitizes interpolated IDs/levels via `sanitize_display()`).
  2. Empty multi-segment `litellm/` sub-tails validating as `VALID` and empty known-provider tails reporting `unknown provider` (`_has_empty_model_tail()` now rejects any empty slash segment after the provider prefix with `"missing model name after provider prefix"`).
