---
phase: 28-declarative-capabilities-hard-pre-filtering
verified: 2026-12-02T01:34:57Z
head: 9c127d9
status: passed
score: 8/8 must-haves verified
behavior_unverified: 0
overrides_applied: 0
requirements_verified:
  - ROUTE-06
  - ROUTE-07
decisions_verified:
  - D-01
  - D-02
  - D-03
  - D-04
  - D-05
---

# Phase 28: Declarative Capabilities & Hard Pre-Filtering Verification Report (`ROUTE-06`, `ROUTE-07`)

**Phase Goal:** Consolidate fragmented model capability tables (per-family effort levels, image vs document modality flags, streaming-tool rules, and context-window limits) into one declarative source, and deterministically pre-filter routing candidates before `build_model_question()` using zero-file-read `@file` attachment inspection and accumulated session token fit (`ROUTE-06`, `ROUTE-07`).
**Verified on `HEAD`:** `9c127d9` (`28-01`: `23e083a`, `28-02`: `3ed6bdd`, `28-03`: `9c127d9`)
**Status:** `passed` (`3/3` Roadmap Success Criteria, `8/8` Plan Must-Have Truths, `2/2` Requirements, `5/5` Locked Decisions, `8/8` Threat Mitigations, `8/8` Full CI Gates)
**Re-verification:** No — initial verification

---

## Goal Achievement

### Roadmap Success Criteria (`ROADMAP.md`)

| # | Success Criterion | Status | Codebase & Live Verification Evidence |
|---|---|---|---|
| 1 | Single declarative capability/`reasoning_families` source drives effort level validation (eliminating Meta effort bypass and OpenAI family drift across `resolve.py` and `cost_context.py`), splits image vs document capability checks, and aligns streaming-tool flags and context windows. | ✓ VERIFIED | `strands_code_cli/model/model_capabilities.py:46-180` consolidates `VALID_EFFORT_LEVELS`, `ReasoningFamilySpec`, `META_EFFORT_SPEC`, `OPENAI_PREFIX_EFFORT_SPECS` (adding `gpt-5.6`, `gpt-6-luna`, `gpt-6.1-terra`), `openai_effort_spec()`, `MEDIA_LESS_RULES`, `DOCUMENT_LESS_ONLY_RULES`, and `NO_STREAMING_TOOLS_RULES`. `model_capabilities.py:35-44,183-352` expands `model-capabilities.yaml` with `images`, `documents`, `effort_levels`, and backward-compatible `media` shorthand. `model/model_switch.py:18-26,62-66,379-440` exposes `supports_images()`, `supports_documents()`, backward-compatible `supports_media()`, `declared_effort_levels()`, and `supports_streaming_tools()`. `model/resolve.py:15-18,125-232` consumes `META_EFFORT_SPEC` & `openai_effort_spec()`. `model/history.py:283-416,525-531` splits image vs document conversion across `convert_media_block()`, `convert_history()`, and `prepare_resumed_history()`. `cost/cost_context.py:102-111` aligns `MODEL_LIMITS` (`gpt-5`..`gpt-5.3`, `gpt-5.5` at `400_000`; `gpt-5.4` & `gpt-5.6-` at `1_050_000`). `routing/core.py:955-964` closes the Meta effort bypass by consulting `declared_effort_levels()` before `_harness_provider_supports_effort()`. |
| 2 | Zero-file-read `inspect_turn_attachments()` in `dispatch/attachments.py` detects image/document tokens and estimates `@file` text tokens via extension + `os.stat` without altering `ask_text` or weakening post-routing `prepare_turn_prompt()` enforcement. | ✓ VERIFIED | `strands_code_cli/dispatch/attachments.py:674-768` defines `TurnAttachmentSignals`, `_stat_regular_within_bounds()`, `_classify_inspected_target()`, `_collect_inspected_signals()`, and `inspect_turn_attachments()`, reusing `extract_at_tokens()`, `_load_read_policy()`, `effective_roots()`, `_resolve_attachment_target()`, `IMAGE_EXT_FORMATS`, `BINARY_DOC_EXT_FORMATS`, and `os.lstat()` (`stat.S_ISREG`) with zero `open`/`os.open`/`read_bytes`/`read_text` calls, bounding by `ATTACHMENT_MAX_COUNT`, `ATTACHMENT_MAX_FILE_BYTES`, and `ATTACHMENT_MAX_TOTAL_BYTES`, failing soft on errors/symlinks/sensitive/outside paths, and leaving `raw_ask` unmodified. `attachments.py:627-671` keeps `prepare_turn_prompt()` authoritative post-routing with split `_unsupported_binary_names()`. |
| 3 | Before building `pick_model`, candidates unable to serve detected attachment modalities or fit `estimate_messages_tokens(agent.messages) + ask/attachment estimate` within `window_for()` are excluded deterministically (holding cleanly with a clear reason if zero candidates remain viable). | ✓ VERIFIED | `strands_code_cli/routing/core.py:826-923` adds `RoutingTurnSignals`, `_candidate_exclusion_reason()`, `_zero_survivors_reason()`, and `filter_viable_candidates()`, called in `decide()` before `build_model_question()`: excludes candidates failing `supports_images()`, `supports_documents()`, or `estimated_tokens >= (AUTO_COMPACT_PCT / 100.0) * window` (fail-open when `window_for()` is `None`); delegates 1 survivor directly to `_decide_single_candidate()` (skipping `pick_model`); holds 0 survivors with `(None, "filter", (0, 0, None), reject_reason)` and zero engine calls. `loop/routing_hook.py:123-156,166-224,291-376,660-699` and `loop/core.py:190-198,1040-1052` wire main-turn and `/btw` context-only signals end-to-end. |

### Observable Truths (`28-01`, `28-02`, `28-03` Plan `must_haves`)

| # | Truth | Status | Evidence |
|---|---|---|---|
| 1 | `model/model_capabilities.py` is the single declarative source for built-in per-family effort specs (`OPENAI_PREFIX_EFFORT_SPECS` adding `gpt-5.6-`, `gpt-6-luna`, `gpt-6.1-terra`, plus `META_EFFORT_SPEC`), split `MEDIA_LESS_RULES` / `DOCUMENT_LESS_ONLY_RULES`, and `NO_STREAMING_TOOLS_RULES`, consumed by `model/model_switch.py`, `model/resolve.py`, and `routing/core.py` (`D-01`). | ✓ VERIFIED | `model_capabilities.py:46-180`; `model_switch.py:20-26,62-66,413-427`; `resolve.py:15-18,125-232`; `routing/core.py:12,955-964`; `tests/model/test_model_capabilities.py:241-255`; `tests/model/test_model_switch.py:6626-6651`. |
| 2 | `~/.config/strands-code/model-capabilities.yaml` supports `images: bool`, `documents: bool`, and `effort_levels: list[str]` (validated against `VALID_EFFORT_LEVELS`) alongside backward-compatible `media: bool` shorthand (`images`/`documents` override `media`) (`D-01`). | ✓ VERIFIED | `model_capabilities.py:35-50,183-352` (`_normalize_effort_token` maps YAML `False -> "off"`, deduplicates, warns and skips invalid/empty lists); `model_switch.py:379-427`; `tests/model/test_model_capabilities.py:178-239`; `tests/model/test_model_switch.py:6596-6624`. |
| 3 | `supports_images(model_id)` and `supports_documents(model_id)` distinguish image-capable/document-less targets (`meta/muse-spark-1.3`, `ollama/llama3.2-vision`), `convert_history()` converts only unsupported block types per modality, and `cost/cost_context.py:MODEL_LIMITS` covers `gpt-5`, `gpt-5.1`, `gpt-5.2`, `gpt-5.3`, `gpt-5.5` while keeping `gpt-5.4` & `gpt-5.6-` at `1_050_000` (`D-01`). | ✓ VERIFIED | `model_switch.py:379-410`; `history.py:283-352,398-410,525-531`; `cost_context.py:102-111`; `tests/model/test_model_switch.py:6568-6595,6652-6693`; `tests/cost/test_cost_context.py:2024-2037`. |
| 4 | `inspect_turn_attachments()` in `dispatch/attachments.py` returns `TurnAttachmentSignals(has_images, has_documents, estimated_text_tokens)` using only `extract_at_tokens()`, policy/confinement/symlink checks (`_resolve_attachment_target`), extension maps (`IMAGE_EXT_FORMATS`, `BINARY_DOC_EXT_FORMATS`), and `os.lstat` (`st.st_size // 4`) without ever opening or reading file contents (`D-02`). | ✓ VERIFIED | `dispatch/attachments.py:674-768` (plus `TurnAttachmentSignals` dataclass); `tests/ui/test_attachments.py:696-752` (monkeypatches `builtins.open`, `os.open`, `Path.read_bytes`, `Path.read_text` to raise `AssertionError`). |
| 5 | `inspect_turn_attachments()` never mutates `ask_text`, respects `ATTACHMENT_MAX_COUNT` / `ATTACHMENT_MAX_FILE_BYTES` / `ATTACHMENT_MAX_TOTAL_BYTES`, and fails soft on unreadable policy, symlinks, sensitive paths, out-of-workspace paths, or missing files so post-routing `prepare_turn_prompt()` stays the authoritative enforcement gate (`D-02`). | ✓ VERIFIED | `dispatch/attachments.py:674-768`; `tests/ui/test_attachments.py:751,753-900`. |
| 6 | `routing/core.py:_effort_supported_by_target()` checks `declared_effort_levels()` before `_harness_provider_supports_effort()`, closing the Meta effort bypass (`prov_cfg is None -> True`) and honoring user `effort_levels` overrides (`D-01`). | ✓ VERIFIED | `routing/core.py:955-977`; `tests/routing/test_routing.py:3432-3481`. |
| 7 | `routing/core.py:decide()` deterministically pre-filters candidates by `RoutingTurnSignals(needs_images, needs_documents, estimated_tokens)` against `supports_images()`, `supports_documents()`, and `estimated_tokens >= 0.80 * window_for()` (fail-open when `window_for()` is `None`) *before* `build_model_question()`; 1 survivor delegates to `_decide_single_candidate()` (skipping `pick_model`), and 0 survivors holds on `current_model` with zero engine calls and a clear diagnostic reason (`D-03`, `D-04`). | ✓ VERIFIED | `routing/core.py:826-923`; `tests/routing/test_routing.py:3483-3642`. |
| 8 | `loop/routing_hook.py` & `loop/core.py` wire main-turn attachment + history token signals into `_route_pre_turn()` and context-only forked history + question tokens into `_route_side_spawn()` (`/btw`, skipping attachment modality filtering), while `prepare_turn_prompt()` and `fork_btw_history()` use split `supports_images()` / `supports_documents()` checks (`D-01`, `D-03`, `D-05`). | ✓ VERIFIED | `loop/routing_hook.py:123-156,166-224,291-376,660-696`; `loop/core.py:190-198,1040-1052`; `dispatch/attachments.py:627-671`; `loop/btw.py:199-297,672-681`; `tests/loop/test_loop_routing.py:2331-2478`; `tests/loop/test_btw.py:2504-2660`; `tests/ui/test_attachments.py:857-900`. |

**Score:** 8/8 truths verified (0 behavior-unverified)

### Required Artifacts

| Artifact | Expected | Status | Details |
|---|---|---|---|
| `strands_code_cli/model/model_capabilities.py` | Declarative `ReasoningFamilySpec`, `OPENAI_PREFIX_EFFORT_SPECS`, `openai_effort_spec`, `META_EFFORT_SPEC`, `MEDIA_LESS_RULES`, `DOCUMENT_LESS_ONLY_RULES`, `NO_STREAMING_TOOLS_RULES`, `CapabilityOverride` | ✓ VERIFIED | Substantive (`369` lines), wired to `model_switch.py` and `resolve.py`, Leaf Layer 6 (`lint-imports` 5/5). |
| `strands_code_cli/model/model_switch.py` | `supports_images()`, `supports_documents()`, `supports_media()`, `declared_effort_levels()` | ✓ VERIFIED | Substantive, wired across `history.py`, `routing/core.py`, `dispatch/attachments.py`, `loop/btw.py`. |
| `strands_code_cli/model/resolve.py` | Shared consumption of `META_EFFORT_SPEC` & `openai_effort_spec` | ✓ VERIFIED | Duplicate OpenAI/Meta tables removed; `openai_supported_efforts()` & `_normalize_meta_effort()` use `model_capabilities.py`. |
| `strands_code_cli/model/history.py` | Per-modality `convert_media_block(..., images_ok=..., documents_ok=...)`, `convert_history()`, `prepare_resumed_history()` | ✓ VERIFIED | `_block_modality_allowed()` gates `image`/`video` vs `document` individually; `prepare_resumed_history()` checks both. |
| `strands_code_cli/cost/cost_context.py` | Aligned OpenAI `MODEL_LIMITS` entries (`gpt-5`..`gpt-5.3`, `gpt-5.5` = `400_000`; `gpt-5.4`/`gpt-5.6-` = `1_050_000`) | ✓ VERIFIED | Keys ordered so `gpt-5.4` and `gpt-5.6-` precede `gpt-5`; restricted-module hygiene passes. |
| `strands_code_cli/dispatch/attachments.py` | `TurnAttachmentSignals`, `inspect_turn_attachments()`, `_unsupported_binary_names()` | ✓ VERIFIED | Zero-file-read `os.lstat` pre-routing inspection + split image/document enforcement in `prepare_turn_prompt()`. |
| `strands_code_cli/routing/core.py` | `RoutingTurnSignals`, `filter_viable_candidates()`, pre-filtered `decide()`, Meta bypass closure in `_effort_supported_by_target()` | ✓ VERIFIED | Pre-filters before `build_model_question()`; 1-survivor calls `_decide_single_candidate()`; 0-survivor returns `(None, "filter", (0, 0, None), reason)`. |
| `strands_code_cli/loop/routing_hook.py` | `_build_main_turn_signals()` & `_build_side_turn_signals()` wired into `_route_pre_turn()` & `_route_side_spawn()` | ✓ VERIFIED | Computes main-turn and `/btw` context-only signals cleanly within DAG (`Layer 2 -> Layer 3/7`). |
| `strands_code_cli/loop/core.py` | `_btw_context_for()` passes `history=list(history)`, `_run_routed_attachment_turn()` passes `raw_text=text, scan_attachments=scan_attachments` | ✓ VERIFIED | All active main-turn and `/btw` routing hooks wired. |
| `strands_code_cli/loop/btw.py` | Split `allow_images` / `allow_documents` in `fork_btw_history()` & `build_btw_agent()` | ✓ VERIFIED | `build_btw_agent()` evaluates `supports_images(target_id)` & `supports_documents(target_id)` separately. |
| `docs/ROUTING.md` | Documented declarative capability overrides & hard pre-filtering (`ROUTE-06`, `ROUTE-07`) | ✓ VERIFIED | Lines `21-45`, `237-250` document `images`/`documents`/`effort_levels`, modality/context pre-filtering, `engine: filter`, and `/btw` scope. |

### Key Link Verification

| From | To | Via | Status | Details |
|---|---|---|---|---|
| `model/model_capabilities.py` | `model/model_switch.py` | Declarative rules & override fields (`images`, `documents`, `effort_levels`) | ✓ WIRED | Imported at `model_switch.py:18-26`, used at `model_switch.py:62-66,379-440`. |
| `model/model_capabilities.py` | `model/resolve.py` | `META_EFFORT_SPEC` & `openai_effort_spec` | ✓ WIRED | Imported at `resolve.py:15-18`, used at `resolve.py:132,167,231`. |
| `model/model_switch.py` | `model/history.py` | `supports_images`, `supports_documents` | ✓ WIRED | Imported at `history.py:12-20`, used at `history.py:398-399,527-528`. |
| `loop/routing_hook.py` | `dispatch/attachments.py` | `inspect_turn_attachments()` in `_build_main_turn_signals()` | ✓ WIRED | Imported at `routing_hook.py:14`, called at `routing_hook.py:131`. |
| `loop/core.py` | `loop/routing_hook.py` | `raw_text`/`scan_attachments` & `history` arguments | ✓ WIRED | Called at `loop/core.py:190-198` (`_route_side_spawn`) and `1040-1052` (`_route_pre_turn`). |
| `routing/core.py` | `model/model_switch.py` | `supports_images`, `supports_documents`, `declared_effort_levels` | ✓ WIRED | Imported at `routing/core.py:11-17`, called at `routing/core.py:845,847,961`. |
| `routing/core.py` | `cost/cost_context.py` | `AUTO_COMPACT_PCT`, `window_for` in `_candidate_exclusion_reason()` | ✓ WIRED | Imported at `routing/core.py:10`, called at `routing/core.py:851-855`. |

### Behavioral Spot-Checks (Live on `HEAD` `9c127d9`)

| Behavior | Command | Result | Status |
|---|---|---|---|
| Full test suite (`tests/`) | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q` | `2351 passed, 20 deselected, 1129 warnings in 67.69s` (exit `0`) | ✓ PASS |
| Rig & restricted-module hygiene (`tests/rig/`, `tests/cost/test_cost_context.py`) | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/rig/ tests/cost/test_cost_context.py -q` | `154 passed, 2 warnings in 10.92s` (exit `0`) | ✓ PASS |
| Ruff lint & format check | `uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts` | `All checks passed!`; `186 files already formatted` (exit `0`) | ✓ PASS |
| Cyclomatic complexity (`CC <= 10`) | `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts` | Exited `0` | ✓ PASS |
| Architecture contracts (7-layer DAG) | `uv run --group dev lint-imports` | `Analyzed 77 files, 312 dependencies. Contracts: 5 kept, 0 broken.` (exit `0`) | ✓ PASS |
| Lockfile & upstream `D-24` boundary | `uv lock --check && test -z "$(git diff ee42ea2 -- strands_code_agent/)"` | `Resolved 143 packages in 2ms`; empty diff (exit `0`) | ✓ PASS |
| Live Python spot-checks (`openai_effort_spec`, `supports_images`/`supports_documents`, Meta bypass closure, `MODEL_LIMITS`, `inspect_turn_attachments`, `convert_history`) | `uv run python -c ...` (2 live scripts on `HEAD`) | Verified `openai_effort_spec("gpt-5.6-terra")`, `("gpt-6-luna")`, `("gpt-6.1-terra")`, `supports_images("meta/muse-spark-1.3") is True`, `supports_documents("meta/muse-spark-1.3") is False`, `_effort_supported_by_target("meta/muse-spark-1.3", "bogus") is False`, `MODEL_LIMITS` `400_000`/`1_050_000` (noting `window_for("openai/gpt-5")` prefers SDK `272000` when SDK `model_info` is queried live, falling back to `MODEL_LIMITS` `400_000`), `inspect_turn_attachments()`, and `convert_history()` | ✓ PASS |

### Requirements & Locked Decisions Coverage

| Item | Description | Status | Evidence |
|---|---|---|---|
| `ROUTE-06` (`D-01`) | Single declarative capability table (`model_capabilities.py`), expanded `model-capabilities.yaml` overrides (`images`, `documents`, `effort_levels`), split `supports_images()` / `supports_documents()`, split `convert_history()` / `prepare_turn_prompt()` / `fork_btw_history()`, OpenAI `MODEL_LIMITS` alignment, and Meta effort bypass closure in `_effort_supported_by_target()` | ✓ SATISFIED | `model_capabilities.py`, `model_switch.py`, `resolve.py`, `history.py`, `cost_context.py`, `routing/core.py:955-964`, `attachments.py:627-671`, `btw.py:199-297,672-681`. |
| `ROUTE-07` (`D-02`..`D-05`) | Zero-file-read `inspect_turn_attachments()` (`D-02`), deterministic modality & 80% context-window pre-filtering before `build_model_question()` (`D-03`), 1-survivor `_decide_single_candidate()` & 0-survivor `engine="filter"` hold (`D-04`), and `/btw` context-only scoping (`D-05`) | ✓ SATISFIED | `attachments.py:674-768`, `routing/core.py:826-923`, `loop/routing_hook.py:123-156,291-376,660-696`, `loop/core.py:190-198,1040-1052`. |

### Anti-Patterns Found

None. Debt-marker scan (`TBD|FIXME|XXX|TODO|HACK|PLACEHOLDER`) across all 10 modified `strands_code_cli/` modules returned zero matches other than the pre-existing `_MEDIA_PLACEHOLDER_RE` regex identifier in `strands_code_cli/model/history.py:28,70`. Restricted-module hygiene (`tests/cost/test_cost_context.py`), `ruff`, `xenon --max-absolute B`, `lint-imports` (5/5), `uv lock --check`, and `D-24` (`git diff ee42ea2 -- strands_code_agent/` empty) all passed cleanly.

### Human Verification Required

None — all Phase 28 requirements (`ROUTE-06`, `ROUTE-07`), locked decisions (`D-01`..`D-05`), and static/runtime gates are deterministically verified by automated tests and live checks on `HEAD`.

### Gaps Summary

No gaps found. All Phase 28 deliverables, contracts, and CI gates are verified on `HEAD` (`9c127d9`).

---

_Verified: 2026-12-02T01:34:57Z_
_Verifier: the agent (gsd-verifier)_
