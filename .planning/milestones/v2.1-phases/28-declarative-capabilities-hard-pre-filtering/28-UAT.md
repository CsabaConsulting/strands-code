---
status: complete
phase: 28-declarative-capabilities-hard-pre-filtering
source:
  - 28-01-SUMMARY.md
  - 28-02-SUMMARY.md
  - 28-03-SUMMARY.md
started: 2026-12-02T01:56:00Z
updated: 2026-12-02T04:43:00Z
head: a357699
---

## Current Test

[testing complete]

## Tests

### 1. Declarative Capability Table, model-capabilities.yaml Overrides & OpenAI MODEL_LIMITS Alignment
expected: |
  - `supports_images()` / `supports_documents()` distinguish image-capable/document-less routes (`meta/muse-spark-1.3`, `ollama/llama3.2-vision`) from text-only routes (`bedrock/meta.llama3-3-70b-instruct-v1:0`).
  - `model-capabilities.yaml` supports `images`, `documents`, and `effort_levels` alongside `media` shorthand, refusing symlinks and normalizing YAML 1.1 `False -> "off"`.
  - `cost/cost_context.py:MODEL_LIMITS` aligns OpenAI context windows (`gpt-5`..`gpt-5.3`, `gpt-5.5` at `400_000`; `gpt-5.4`, `gpt-5.6`+, `gpt-6*` at `1_050_000`).
result: pass
evidence: |
  Live functional & adversarial pre-check re-run on HEAD (490534b after fix commit):
  - Fixed & Cleared (`490534b`): `_best_hit(MODEL_LIMITS, "openai/gpt-5.6") == 1_050_000` and `"openai/gpt-5.6-mini" == 1_050_000` (`cost_context.py:104`), and `declared_effort_levels("meta/llama-3-8b") == ()` & `declared_effort_levels("meta/muse-embedding") == ()` (`model_switch.py:425-430`).
  - Cleared: `supports_images("meta/muse-spark-1.3") is True`, `supports_documents("meta/muse-spark-1.3") is False`; `ollama/llama3.2-vision` (`images=True, documents=False`); `bedrock/meta.llama3-3-70b-instruct-v1:0` (`images=False, documents=False`); `model-capabilities.yaml` `media: false` + `images: true` override precedence, two-rule file-order precedence, YAML 1.1 `effort_levels: [off]` (`False -> "off"`) normalization, and symlink refusal (`ValueError`); `pytest tests/cost/test_cost_context.py tests/model/test_model_switch.py tests/routing/test_routing.py -q` (514 passed, 6 deselected), `ruff`, `xenon`, `lint-imports` (5/5), and `D-24` all passed.
  - Gaps found: None.

### 2. Meta Effort Bypass Closure & Per-Family Effort Validation
expected: |
  `_effort_supported_by_target()` checks `declared_effort_levels()` before `_harness_provider_supports_effort()`, closing the Meta `prov_cfg is None -> True` effort bypass and honoring OpenAI family specs and `model-capabilities.yaml` `effort_levels` overrides.
result: pass
evidence: |
  Live functional & adversarial pre-check on HEAD (490534b):
  - Cleared: `_effort_supported_by_target("meta/muse-spark-1.3", ...)` accepts `auto`/`off`/`minimal`/`low`/`medium`/`high`/`xhigh`/`max` and rejects `bogus`/`none`/`ultra`/`HIGH`/`""`; `meta/llama-3-8b` rejects `high` and accepts `off`; OpenAI `gpt-5.6`, `gpt-5.6-terra`, `gpt-6-luna`, `gpt-6.1-sol`, `gpt-6.1-terra`, and `bedrock-mantle/openai.gpt-6.1-terra` accept `low`/`medium`/`high`/`xhigh` and reject `minimal`/`max`/`bogus` (matching `openai_supported_efforts()` and `_target_openai_effort()` remapping); `-pro`, `gpt-oss`, and `gpt-4o` stay exact; `model-capabilities.yaml` `effort_levels` overrides restrict both `_effort_supported_by_target()` and `default_levels_for_model()`; single-candidate `decide()` rejects unsupported Meta/OpenAI effort levels cleanly.
  - Gaps found: None.

### 3. Zero-File-Read `inspect_turn_attachments()` & Split Post-Routing Media Enforcement
expected: |
  `inspect_turn_attachments()` in `dispatch/attachments.py` detects image/document tokens and estimates `@file` text tokens (`st_size // 4`) using only policy/confinement/symlink checks + `os.lstat` with zero file reads, without mutating `ask_text`, while post-routing `prepare_turn_prompt()` stays the authoritative enforcement gate with split image/document rejection.
result: pass
evidence: |
  Live functional & adversarial pre-check re-run on HEAD (a357699 after fix commit):
  - Fixed & Cleared (`a357699`): `_collect_inspected_signals()` now validates `_classify_inspected_target()` before adding to `seen`, so `10` (`ATTACHMENT_MAX_COUNT`) directory/oversized tokens before `@café.PNG` still return `TurnAttachmentSignals(has_images=True, has_documents=False, estimated_text_tokens=0)` while `10` valid regular files still cap `@extra.png`.
  - Cleared: zero attachment file reads (`builtins.open`, `os.open`, `Path.read_bytes`, `Path.read_text` guarded to allow only `policy.toml`); Unicode/uppercase extensions + trailing punctuation (`@café.PNG, @DOC.PDF.`); duplicate token dedupe (`@notes.txt @notes.txt` -> 100 tokens); fail-soft skipping on intermediate symlink dir (`@symdir/inner.png`), `.agent/policy.toml` `[[deny]]` (`@secret/deny.png`), symlinked `.agent/policy.toml`, `.env`, `~/.ssh/id_rsa`, NUL-byte token, `../../etc/passwd`, FIFO (`@pipe.png`), oversized sparse file (`> 10 MB`), and `scan_attachments=False`; split `prepare_turn_prompt()` on `meta/muse-spark-1.3` accepts `@café.PNG`, rejects `@DOC.PDF`, and rejects only `DOC.PDF` on `@café.PNG @DOC.PDF`; `pytest tests/ui/test_attachments.py tests/cost/test_cost_context.py -q` (130 passed), `ruff`, `xenon`, `lint-imports` (5/5), and `D-24` all passed.
  - Gaps found: None.

### 4. Deterministic Modality & `80%` Context-Window Pre-Filtering
expected: |
  `routing/core.py:decide()` deterministically filters candidates via `RoutingTurnSignals(needs_images, needs_documents, estimated_tokens)` before `build_model_question()` (excluding models failing `supports_images()`, `supports_documents()`, or `estimated_tokens >= 0.80 * window_for()`, failing open when `window_for()` is `None`), routes 1 survivor via `_decide_single_candidate()`, and holds 0 survivors with `engine="filter"` and zero engine calls.
result: pass
evidence: |
  Live functional & adversarial pre-check on HEAD (a357699):
  - Cleared: multi-reason 0-survivor hold combines all exclusion reasons (`no candidate supports image attachments; no candidate supports document attachments; no candidate fits ~110k token context`), returns `(None, "filter", (0, 0, None), detail)` with zero `build_model_question` or engine calls, does not pause routing (`is_pause_detail(detail) is False`), and renders cleanly in `/cost` (`via filter [held] $0.0000`); 1-survivor (single-level & multi-level) skips `build_model_question` via `_decide_single_candidate()`; 2+ survivors pass only the viable subset to `build_model_question`; exact `80%` threshold (`AUTO_COMPACT_PCT`) excludes at `>=` and keeps at `thresh - 1`; `window_for() is None` fails open at `5M` tokens; tiny overflow floors at `~1k`; `model-capabilities.yaml` overrides steer pre-filtering; disabled routing (`order=()`) returns `"off"` before filtering.
  - Gaps found: None.

### 5. Main-Turn Wiring, `/btw` Context-Only Scoping & Split History Conversion
expected: |
  Main-turn `_route_pre_turn()` passes attachment + `agent.messages` token signals, `/btw` `_route_side_spawn()` passes context-only forked history + question tokens (no attachment modality filtering), and `convert_history()` / `prepare_resumed_history()` / `fork_btw_history()` convert only unsupported image vs document blocks.
result: pass
evidence: |
  Live functional & adversarial pre-check on HEAD (a357699):
  - Cleared: `_build_main_turn_signals()` inspects `raw_text` over `ask_text` and sums `agent.messages` + `ask_text // 4` + `@file` text tokens (`310` with `scan_attachments=True`, `110` with `scan_attachments=False` and both modality flags `False`); `_route_pre_turn()` on 0 survivors holds `current_model` with `engine="filter"`, `held=True`, and `is_paused() is False`; `/btw` `_build_side_turn_signals()` and `_route_side_spawn()` never invoke `inspect_turn_attachments()` even with `@shot.png @spec.pdf` in the question, yet drop 128k `openai/gpt-4o` on `~110k` history and route via 1-survivor fast path (`skip pick_model`) to `meta/muse-spark-1.3`; `convert_history()`, `prepare_resumed_history()`, and `fork_btw_history()` split image vs document conversion (top-level and nested inside `toolResult['content']`) without mutating caller inputs.
  - Gaps found: None.

## Summary

total: 5
passed: 5
issues: 0
pending: 0
skipped: 0

## Gaps

None open (2 adversarial pre-check code gaps surfaced and fixed atomically during UAT at 490534b and a357699 before sign-off).
