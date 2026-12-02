---
phase: 28-declarative-capabilities-hard-pre-filtering
plan: "01"
subsystem: model
tags: [capabilities, reasoning, effort, modalities, history, cost-context, openai, meta]
requires: []
provides:
  - "Single declarative capability source in `strands_code_cli/model/model_capabilities.py`: `ReasoningFamilySpec`, `META_EFFORT_SPEC`, `OPENAI_PREFIX_EFFORT_SPECS`, `openai_effort_spec()`, `MEDIA_LESS_RULES`, `DOCUMENT_LESS_ONLY_RULES`, `NO_STREAMING_TOOLS_RULES`, `VALID_EFFORT_LEVELS`, and `CapabilityOverride(images, documents, effort_levels)` (`D-01`)"
  - "Split modality and declared effort APIs in `strands_code_cli/model/model_switch.py`: `supports_images()`, `supports_documents()`, backward-compatible `supports_media()`, and `declared_effort_levels()` (`D-01`)"
  - "Shared capability table consumption in `strands_code_cli/model/resolve.py` (`openai_effort_spec`, `META_EFFORT_SPEC`) (`D-01`)"
  - "Per-modality `convert_media_block(..., images_ok=..., documents_ok=...)`, `_block_modality_allowed()`, `convert_history()`, and `prepare_resumed_history()` in `strands_code_cli/model/history.py` (`D-01`)"
  - "Aligned OpenAI `MODEL_LIMITS` entries (`gpt-5`, `gpt-5.1`, `gpt-5.2`, `gpt-5.3`, `gpt-5.5` at `400_000`; `gpt-5.4` & `gpt-5.6-` at `1_050_000`) in `strands_code_cli/cost/cost_context.py` (`D-01`)"
affects:
  - strands_code_cli/model/model_capabilities.py
  - strands_code_cli/model/model_switch.py
  - strands_code_cli/model/resolve.py
  - strands_code_cli/model/history.py
  - strands_code_cli/cost/cost_context.py
  - tests/model/test_model_capabilities.py
  - tests/model/test_model_switch.py
  - tests/cost/test_cost_context.py
tech-stack:
  added: []
  patterns:
    - "Layer 6 leaf isolation: `model/model_capabilities.py` imports only stdlib, `platformdirs`, `yaml`, and `platform_io`, exporting declarative specs consumed by `model_switch.py` and `resolve.py` with zero circular imports (`lint-imports` 5/5)"
    - "Per-field user override precedence (`_override_verdict(model_id, *fields)`): `images`/`documents` override `media` shorthand on matching rules, and `effort_levels` validates strictly against `VALID_EFFORT_LEVELS` with YAML 1.1 `False -> 'off'` normalization"
key-files:
  created:
    - .planning/phases/28-declarative-capabilities-hard-pre-filtering/28-01-SUMMARY.md
  modified:
    - strands_code_cli/model/model_capabilities.py
    - strands_code_cli/model/model_switch.py
    - strands_code_cli/model/resolve.py
    - strands_code_cli/model/history.py
    - strands_code_cli/cost/cost_context.py
    - tests/model/test_model_capabilities.py
    - tests/model/test_model_switch.py
    - tests/cost/test_cost_context.py
decisions:
  - "Extracted `_normalize_effort_token()`, `_openai_prefix_lookup()`, and `_block_modality_allowed()` so all new/modified functions and tests stay at `CC <= 10` (`xenon --max-absolute B`)"
  - "Preserved `_MEDIA_LESS = MEDIA_LESS_RULES`, `_NO_STREAMING_TOOLS = NO_STREAMING_TOOLS_RULES` in `model_switch.py`, and `convert_media_block(block, *, media_ok=True, images_ok=None, documents_ok=None)` in `history.py` for full backward compatibility with `loop/btw.py` and existing callers"
requirements-completed:
  - ROUTE-06
status: complete
completed: "2026-12-01T23:39:17Z"
---

# Phase 28 Plan 01: Declarative Capability Table, User Overrides, Split Modalities & OpenAI Limits (`ROUTE-06`) Summary

Consolidated effort-level tables, media/document modality rules, streaming-tool rules, expanded `model-capabilities.yaml` overrides (`images`, `documents`, `effort_levels`), split-modality history conversion, and OpenAI `MODEL_LIMITS` into a single Layer 6 declarative source (`ROUTE-06`, `D-01`).

## Summary of Changes
- **Declarative capability table & override schema (`D-01`, `T-28-01`, `T-28-03`):**
  - Added `VALID_EFFORT_LEVELS`, `ReasoningFamilySpec`, `META_EFFORT_SPEC`, `OPENAI_PREFIX_EFFORT_SPECS`, `_has_dash_prefix()`, `_openai_special_effort_spec()`, `_openai_prefix_lookup()`, `openai_effort_spec()`, `MEDIA_LESS_RULES`, `DOCUMENT_LESS_ONLY_RULES`, and `NO_STREAMING_TOOLS_RULES` in [strands_code_cli/model/model_capabilities.py](../../../strands_code_cli/model/model_capabilities.py), adding `gpt-5.6`, `gpt-6-luna`, and `gpt-6.1-terra` alongside existing OpenAI rules.
  - Expanded `_ENTRY_KEYS` and `CapabilityOverride` with `images: bool | None`, `documents: bool | None`, and `effort_levels: tuple[str, ...] | None`; added `_normalize_effort_token()` and `_parse_effort_levels()` (normalizing YAML 1.1 `False -> "off"`, deduplicating order-preservingly, warning and skipping non-list, empty, or unknown entries) and generalized `_parse_effect_fields()`.
- **Split modalities & declared effort lookup (`D-01`, `T-28-02`):**
  - Updated [strands_code_cli/model/model_switch.py](../../../strands_code_cli/model/model_switch.py) to import `DOCUMENT_LESS_ONLY_RULES`, `MEDIA_LESS_RULES`, `META_EFFORT_SPEC`, `NO_STREAMING_TOOLS_RULES`, and `openai_effort_spec` (retaining `_MEDIA_LESS` and `_NO_STREAMING_TOOLS` aliases).
  - Generalized `_override_verdict(model_id, *fields)` and exposed `supports_images()`, `supports_documents()`, backward-compatible `supports_media()` (`supports_images(id) or supports_documents(id)`), and `declared_effort_levels()`.
- **Shared spec consumption in `resolve.py` & split-modality `history.py` (`D-01`, `T-28-02`):**
  - Updated [strands_code_cli/model/resolve.py](../../../strands_code_cli/model/resolve.py) to consume `META_EFFORT_SPEC` and `openai_effort_spec` from `model_capabilities.py`, removing local `_META_EFFORT_LEVELS`, `_OPENAI_PREFIX_EFFORT_SPECS`, `_openai_special_effort_spec`, and `_openai_effort_spec`.
  - Added `_block_modality_allowed()` and updated `_convert_tool_result_item()`, `_convert_tool_result_block()`, `convert_media_block()`, `_convert_block()`, `convert_history()`, and `prepare_resumed_history()` in [strands_code_cli/model/history.py](../../../strands_code_cli/model/history.py) so image-capable/document-less targets (`meta/muse-spark-1.3`, `ollama/llama3.2-vision`) preserve `image`/`video` blocks while converting `document` blocks to placeholders.
- **Aligned OpenAI `MODEL_LIMITS` (`D-01`):**
  - Updated `MODEL_LIMITS` in [strands_code_cli/cost/cost_context.py](../../../strands_code_cli/cost/cost_context.py) to add `"gpt-5.5"`, `"gpt-5.3"`, `"gpt-5.2"`, `"gpt-5.1"`, and `"gpt-5"` (`400_000`) while keeping `"gpt-5.4"` and `"gpt-5.6-"` at `1_050_000`.
- **Regression tests (`ROUTE-06`):**
  - Added `TestPhase28DeclarativeOverrides` in [tests/model/test_model_capabilities.py](../../../tests/model/test_model_capabilities.py), `TestPhase28SplitModalitiesAndDeclaredEffort` in [tests/model/test_model_switch.py](../../../tests/model/test_model_switch.py), and `test_openai_model_limits_parity` in [tests/cost/test_cost_context.py](../../../tests/cost/test_cost_context.py).

## Deviations from Plan
- None — plan executed as specified (commits deferred to parent orchestrator for atomic Wave 1 commit alongside `28-02`).

## Verification
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/model/ tests/cost/test_cost_context.py -q` -> `350 passed, 17 warnings in 14.59s`
- `uv run --group dev ruff check strands_code_cli/model strands_code_cli/cost/cost_context.py tests/model/test_model_capabilities.py tests/model/test_model_switch.py tests/cost/test_cost_context.py` -> `All checks passed!`
- `uv run --group dev ruff format --check strands_code_cli/model strands_code_cli/cost/cost_context.py tests/model/test_model_capabilities.py tests/model/test_model_switch.py tests/cost/test_cost_context.py` -> `13 files already formatted`
- `uv run --group dev xenon --max-absolute B strands_code_cli/model strands_code_cli/cost/cost_context.py tests/model/test_model_capabilities.py tests/model/test_model_switch.py tests/cost/test_cost_context.py` -> exited `0` (`CC <= 10`)
- `uv run --group dev lint-imports` -> `Analyzed 77 files, 311 dependencies.` / `Contracts: 5 kept, 0 broken.`
- `test -z "$(git diff ee42ea2 -- strands_code_agent/)"` -> exited `0` (`D-24` intact)

## Self-Check: PASSED
- All 8 modified files and `28-01-SUMMARY.md` exist on disk and verified clean via `pytest`, `ruff`, `xenon`, `lint-imports`, and `git diff ee42ea2 -- strands_code_agent/`.
