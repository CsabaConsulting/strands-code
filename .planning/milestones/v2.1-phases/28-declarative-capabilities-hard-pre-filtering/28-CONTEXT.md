# Phase 28: Declarative Capabilities & Hard Pre-Filtering (vSR #5 & #1) — Context

**Gathered:** 2026-12-01
**Status:** Ready for planning (`D-01`..`D-05` locked)
**Requirements:** `ROUTE-06`, `ROUTE-07`
**Source Todos:** [.planning/todos/pending/2026-11-29-vsr-inspired-routing-and-effort-enhancements.md](../../todos/pending/2026-11-29-vsr-inspired-routing-and-effort-enhancements.md) (#5, #1) — stays open until Phase 29 completes #2, #3, #4.
**Baseline `HEAD`:** `6eced4a` (Phase 27 complete, `2,324` default tests + `153` rig/hygiene tests green)

---

## 1. Phase Goal

Consolidate fragmented model capability tables (per-family effort levels, image vs document modality flags, streaming-tool rules, and context-window limits) into one declarative source, and deterministically pre-filter routing candidates before `build_model_question()` using zero-file-read `@file` attachment inspection and accumulated session token fit (`ROUTE-06`, `ROUTE-07`).

---

## 2. Peer Parity Snapshot (`HEAD` `6eced4a`)

| Provider / Surface | Current Effort Source | Current Modality & Streaming Source | Known Drift / Gap Resolved in Phase 28 |
|---|---|---|---|
| `anthropic` | Harness `_PROVIDERS` + `_REASONING_SUPPORT` (`model_switch.py:50`) | Single `supports_media` bool; fail-open streaming | Needs separate `supports_images` / `supports_documents` |
| `bedrock` | Harness `_bedrock_levels` (`routing/core.py:865-868`) | Single `supports_media` (`_MEDIA_LESS`) + `_NO_STREAMING_TOOLS` | Consolidate into declarative capability table |
| `google` | Harness `_PROVIDERS` + Gemini 2.5 compat (`resolve.py:64-121`) | Single `supports_media` bool; fail-open streaming | Unified declarative capability lookup |
| `openai` & `bedrock-mantle/openai.*` | `_OPENAI_PREFIX_EFFORT_SPECS` (`resolve.py:124-176`) | Single `supports_media` (`bedrock/openai` excluded) | Effort table missed `gpt-5.6-*`, `gpt-6-luna`, `gpt-6.1-terra`; `MODEL_LIMITS` missed `gpt-5`..`gpt-5.3`, `gpt-5.5` |
| `meta` | `_META_EFFORT_LEVELS` (`resolve.py:31`) | Single `supports_media` bool (Muse images vs binary docs) | **Bypass bug:** `routing/core.py:869-871` returned `True` when `prov_cfg is None` on `"meta"` |
| `litellm` / `ollama` | `supports_reasoning()` -> `False` (`auto`/`off`) | `_MEDIA_LESS` (OpenRouter Llama 3.1/3.3) | Per-provider/family `images` vs `documents` distinction + user override support |
| Pre-turn routing (`loop/core.py:1034-1050`) | Runs *before* `prepare_turn_prompt()` | Zero pre-routing attachment or context-fit check | Can route `@image`/`@pdf` to text-only model or overflow smaller context windows |

---

## 3. Locked Design Decisions

### `D-01` — Single Declarative Capability Table & Backward-Compatible `model-capabilities.yaml` Schema (`ROUTE-06`)

1. **Single declarative source in `strands_code_cli/model/model_capabilities.py` (Layer 6):**
   - Consolidate built-in `REASONING_FAMILIES` / capability entries covering OpenAI families (adding `gpt-5.6-*`, `gpt-6-luna`, `gpt-6.1-terra` alongside existing `gpt-5*`/`gpt-6*`/`o1`/`o3`/`o4`/`gpt-oss` entries), Meta Muse effort levels (`("minimal", "low", "medium", "high", "xhigh", "max")`), built-in `images` vs `documents` modality rules, and `streaming_tools` rules.
   - Consume this single source across `model/model_switch.py`, `model/resolve.py`, and `routing/core.py` without circular imports or upward Layer 6 imports (`lint-imports` 5/5 preserved).
   - Close the Meta effort bypass in `routing/core.py:_harness_provider_supports_effort()`: declared capability families (OpenAI & Meta) validate directly against the declarative capability table so arbitrary invalid effort strings are rejected on `meta/...` rather than falling through `prov_cfg is None -> True`.
   - Align `cost/cost_context.py:MODEL_LIMITS` for missing OpenAI models (`gpt-5`, `gpt-5.1`, `gpt-5.2`, `gpt-5.3`, `gpt-5.5`) so `window_for()` stays consistent with `REASONING_FAMILIES` (keeping restricted-module hygiene intact).
2. **Backward-compatible `~/.config/strands-code/model-capabilities.yaml` expansion:**
   - Keep `media: bool` working as shorthand affecting both `images` and `documents`.
   - Add optional `images: bool`, `documents: bool`, and `effort_levels: list[str]` fields to override rules (`images`/`documents` win over `media` when both appear on a matching entry; `effort_levels` validates strictly against known canonical effort names and warns + skips invalid/empty entries).
3. **Separate modality helpers:**
   - Expose `supports_images(model_id)` and `supports_documents(model_id)` cleanly while preserving `supports_media(model_id)` as backward-compatible composite (`supports_images(model_id) and supports_documents(model_id)` or targeted per-block checks where image vs document blocks are separated in `dispatch/attachments.py` / `model/history.py`).

### `D-02` — Zero-File-Read `inspect_turn_attachments()` (`ROUTE-07`)

- Add `TurnAttachmentSignals(has_images: bool, has_documents: bool, estimated_text_tokens: int)` and `inspect_turn_attachments(raw_ask: str, *, cwd: str | Path | None = None, scan_attachments: bool = True) -> TurnAttachmentSignals` in `strands_code_cli/dispatch/attachments.py`.
- Implementation constraints:
  - Reuse existing `extract_at_tokens()`, `_load_read_policy()`, `effective_roots()`, `_resolve_attachment_target()`, `IMAGE_EXT_FORMATS`, and `BINARY_DOC_EXT_FORMATS` (no duplicate path-confinement/symlink checks).
  - Never open or read file bytes (`open()` / `read_bytes()` forbidden during pre-routing inspection).
  - Use extension lookup for images (`has_images = True`) vs binary docs (`has_documents = True`) and `os.stat().st_size // 4` for text files (capped cleanly under `ATTACHMENT_MAX_COUNT`, `ATTACHMENT_MAX_FILE_BYTES`, and `ATTACHMENT_MAX_TOTAL_BYTES`).
  - Leave `ask_text` completely unmodified and fail soft on unreadable policy / missing targets so post-routing `prepare_turn_prompt()` remains the sole authoritative security, policy, and binary-decoding gate.

### `D-03` — Deterministic Modality & Context-Window Pre-Filtering (`ROUTE-07`)

- Define a lightweight immutable `RoutingTurnSignals(needs_images: bool = False, needs_documents: bool = False, estimated_tokens: int = 0)` dataclass in `routing/` and pass it from `loop/` (`_route_pre_turn()` / `_route_side_spawn()`) into `routing/core.py:decide()`, keeping `routing` strictly below `dispatch` and `loop` in the 7-layer DAG.
- Compute main-turn `estimated_tokens = estimate_messages_tokens(agent.messages) + len(ask_text) // 4 + attach_signals.estimated_text_tokens`.
- Deterministically exclude candidates before `build_model_question()` when any hard constraint fails:
  - `signals.needs_images and not supports_images(candidate.id)`
  - `signals.needs_documents and not supports_documents(candidate.id)`
  - `window = window_for(candidate.id)` is not `None` and `signals.estimated_tokens >= (AUTO_COMPACT_PCT / 100.0) * window` (`80%` threshold, matching `AUTO_COMPACT_PCT` in `cost/cost_context.py`; fail-open when `window_for()` returns `None`).

### `D-04` — Survivor Handling (`>= 2` vs `1` vs `0` Viable Candidates) (`ROUTE-07`)

- **`>= 2` survivors:** Pass the surviving candidate list into `build_model_question()` and normal multi-candidate routing.
- **`1` survivor:** Route directly through `_decide_single_candidate()` on that single surviving candidate (skipping `pick_model` since only one candidate can serve the turn; running `pick_effort` only if it advertises `> 1` level).
- **`0` survivors:** Hold immediately on `current_model` with zero engine calls (`engine="filter"` or `"none"`) and a specific non-empty diagnostic reason (e.g., `"no candidate supports image attachments"`, `"no candidate supports document attachments"`, `"no candidate fits ~{k}k token context"`).

### `D-05` — `/btw` Side-Channel Pre-Filtering Scope (`ROUTE-07`)

- In `/btw` side spawns (`loop/core.py:_btw_context_for()` -> `loop/routing_hook.py:_route_side_spawn()`), compute `estimated_tokens = estimate_messages_tokens(history) + len(question) // 4` and pass `RoutingTurnSignals(needs_images=False, needs_documents=False, estimated_tokens=estimated_tokens)` into `decide()`.
- Attachment modality filtering stays off for `/btw` because `/btw` does not resolve `@file` attachments and Phase 25 `fork_btw_history()` already converts media blocks to placeholders when routing to media-less candidates.

---

## 4. Non-Negotiable Constraints & Deferred Items

- **vSR Guardrails preserved:** No semantic cache, no keyword/length heuristics (`docs/ROUTING.md` invariant stays intact), deterministic hard capability/context limits only.
- **Static CI & repo invariants:** Zero edits to `strands_code_agent/` (`D-24`), restricted-module hygiene (`tests/cost/test_cost_context.py` — zero `os.environ`/`os.getenv` and zero unnegated `"budget"`, `"enforce"`, `"quota"`, `"halt"`), `xenon --max-absolute B` (`CC <= 10`), `lint-imports` (`5 kept, 0 broken`), and `ruff check` + `ruff format --check`.
- **Deferred to Phase 29 (`ROUTE-08`, `ROUTE-09`, `ROUTE-10`):** SAAR prefix-cache economics, multi-turn `user_feedback` escalation metadata, and 1-RTT multi-question routing.
