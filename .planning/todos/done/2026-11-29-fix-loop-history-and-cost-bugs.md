---
created: 2026-11-29T17:04:00-08:00
title: Fix REPL loop, subagent, history, cost, and session bugs (16 findings)
area: loop
priority: high
source: full-codebase-audit (2026-11-29)
files:
  - strands_code_cli/loop/subagent.py
  - strands_code_cli/loop/core.py
  - strands_code_cli/loop/pump.py
  - strands_code_cli/loop/btw.py
  - strands_code_cli/loop/memory_review.py
  - strands_code_cli/policy/policy_gate.py
  - strands_code_cli/cost/cost_context.py
  - strands_code_cli/cost/live_pricing.py
  - strands_code_cli/model/history.py
  - strands_code_cli/session/session_index.py
---

## Overview

Sixteen runtime REPL loop, subagent, history conversion, cost/context, and session-index bugs discovered during the full `strands_code_cli/` audit (7 HIGH, 8 MEDIUM, 1 LOW).

---

### 1. [HIGH] `_wrap_subagent_cleanup` closes live Monty `python_repl` sessions of concurrent sibling and outer-parent subagents

- **Locations:** `strands_code_cli/loop/subagent.py:269, 317, 336-337, 341-360`
- **Trigger / Repro:**
  - **Parallel subagents:** Parent model emits two `subagent` tool calls in one turn (`ConcurrentToolExecutor`). Both `child_A` and `child_B` enter shared `built_children` (neither is in `tool._pending`); `child_A` finishes first.
  - **Nested depth-2 subagent:** `child_A` calls `subagent` (reusing the same `tool` via `consumer_by_name["subagent"] = tool`), spawning `grandchild_B`, which returns while `child_A` still runs.
- **Actual vs Expected:**
  - **Actual:** `_closing_stream`'s `finally:` closes `close_agent_repls(child)` for every entry in `built_children` not in `tool._pending` and wipes `built_children[:]`. When `child_A` (or `grandchild_B`) finishes, it destroys the still-running sibling/parent Monty VM mid-execution and stops tracking it.
  - **Expected:** Track and close only the specific child(ren) owned by the finishing `stream()` invocation (or track in-flight active children separately from `tool._pending`).

---

### 2. [HIGH] Session exit deadlocks (and side-only Ctrl-C fails to abort approval wait) when `/btw` delegates to `subagent`

- **Locations:**
  - `strands_code_cli/loop/core.py:1043-1057, 1192`
  - `strands_code_cli/loop/subagent.py:198`
  - `strands_code_cli/policy/policy_gate.py:293-296, 758`
- **Trigger / Repro:** A `/btw` side agent outlives the main turn (idle gap) and spawns a `subagent` whose child triggers a gated tool (`broker.request(...)`). User exits via `Ctrl-D` / `/exit` (or mid-turn presses Ctrl-C and cancels `"Side answer"` only).
- **Actual vs Expected:**
  - **Actual:** Child registers with tag `"subagent"`, for which `broker.cancel_for("subagent")` is `None`, falling back to `self._cancel` (an unreferenced `threading.Event()` in idle gap at `core.py:1192`, or `main`'s unset `cancel_event` mid-turn). On exit, `_close_loop_session` sets `btw.cancel_event.set()` and blocks forever in `side_pool.shutdown(wait=True)` before `finally: session_pump.__exit__()` can abort queued requests.
  - **Expected:** Subagents spawned under `/btw` should inherit the `"btw"` cancel signal, and `_close_loop_session` should signal/exit `session_pump` before joining `side_pool`.

---

### 3. [HIGH] Completed `/btw` turns are lost from history & `/cost` (and leak past `/clear`) on main-turn error or cancellation

- **Locations:**
  - `strands_code_cli/loop/pump.py:198-201, 529-539, 560-583, 645-646`
  - `strands_code_cli/loop/core.py:367-388, 590-595, 670-684, 1040, 1414-1425`
- **Trigger / Repro:** Start a main turn and submit `/btw <question>`. Either (a) `/btw` completes before the main turn fails with an API error, or (b) press Ctrl-C and cancel **"Main task"** only (reaping side into `btw.pending` before raising `KeyboardInterrupt`). Then inspect `/cost`, exit, or run `/clear` + another turn.
- **Actual vs Expected:**
  - **Actual:** `_pump_collect_result` raises before flushing `btw.pending` to `agent.messages`, `_announce_turn_usage` is skipped, and `/clear` does not wipe `btw.pending`. Completed `/btw` turns and spend vanish from history/`/cost` and can inject pre-clear Q&A into a cleared session on the next turn.
  - **Expected:** Flush completed `btw.pending` into `agent.messages` and `session_turns` even on main-turn error/cancel, and clear pending entries on `/clear`.

---

### 4. [HIGH] Boundary memory review `revise` ignores `proposal.body` (sending empty text) and leaves the proposal in `CurateQueue` forever

- **Locations:**
  - `strands_code_cli/loop/memory_review.py:125-135, 361-374`
  - `strands_code_cli/loop/core.py:1082-1093, 1235-1281`
- **Trigger / Repro:** Queue a proposal via `/init` or fact promotion, choose **`revise`** at `review_memory_queue`, enter an instruction, accept in `consume_revise_turn`, and continue to the next prompt boundary.
- **Actual vs Expected:**
  - **Actual:** `_arm_revise_from_review` ignores `proposal.body` and reads `read_memory_section(proposal.section) or ""` (`""` for all promoted/new sections, stale text for stale sections). Neither `review_memory_queue` nor `consume_revise_turn` removes the proposal from `curate_queue`, so the original proposal re-prompts on the next turn.
  - **Expected:** Seed revision from `proposal.body` (merging with existing section if needed), validate non-empty instruction consistently, and remove/resolve the proposal from `CurateQueue` once accepted.

---

### 5. [HIGH] `estimate_messages_tokens` calls `str()` on raw binary `bytes` inside `toolResult["content"]` (~300x inflation, false auto-compaction)

- **Locations:**
  - `strands_code_cli/cost/cost_context.py:905-935`
  - Callers: `model/model_switch.py:467`, `loop/history.py:207-212`, `cost/cost_context.py:952`, `routing/questions.py:87`
- **Trigger / Repro:** Read a 512 KB-1.5 MB image or PDF with the `read` tool (`toolResult["content"] = [{"image": {"format": "png", "source": {"bytes": b"..."}}}]`), then run `/context` or switch via `/model`.
- **Actual vs Expected:**
  - **Actual:** Line 917 executes `len(str(tool_result.get("content", "")))`, `repr()`-escaping raw bytes (`\xNN`) so a 512 KB PNG inflates to ~1.47M chars (**367,523 tokens**, >1M at 1.5 MB). `/context` reports >100%, `estimate_fit()` triggers destructive auto-compaction on switches, and routing cost deltas skew.
  - **Expected:** Exclude raw binary `bytes` payloads inside `toolResult["content"]` (count only text/json or a fixed small token estimate per media block).

---

### 6. [HIGH] `compact_messages` emits consecutive `role: "user"` messages rejected by Bedrock Converse

- **Locations:**
  - `strands_code_cli/cost/cost_context.py:1055-1068, 1096-1109`
  - Callers: `dispatch/session_cmd.py:81`, `loop/history.py:212`
- **Trigger / Repro:**
  1. Compact any standard alternating >10-message conversation (e.g. 12 messages) with default `keep_recent=10`: `cut=2`, so `recent[0]` is `"user"`.
  2. Or compact a history ending in `assistant` whose last real user message was in `old`, leaving a replayed `"user"` message at idle before the user's next turn.
- **Actual vs Expected:**
  - **Actual:** Emits `[user (summary), user (recent[0]), assistant, ...]` or `[..., assistant, user (replayed), user (next ask)]`. Verified live: `BedrockModel._format_bedrock_messages` preserves consecutive `user` roles verbatim, failing Bedrock Converse with `ValidationException`.
  - **Expected:** Merge summary content into `recent[0]` when `recent[0]["role"] == "user"`, and avoid emitting a dangling trailing `user` message at idle boundaries.

---

### 7. [HIGH] Media blocks (`image`/`document`/`video`) inside `toolResult["content"]` are never converted to placeholders on media-less targets

- **Locations:**
  - `strands_code_cli/model/history.py:69-79, 194-206`
  - Caller: `loop/history.py:192-197`; producer: `strands_harness/tools/read.py`
- **Trigger / Repro:** Call `read` on a PNG/PDF on a multimodal model, then switch via `/model` or routing to a media-less model (`bedrock/openai.gpt-oss-120b`, `bedrock/meta.llama3-3-70b-instruct-v1:0`, `bedrock/deepseek.r1-v1:0`, `litellm/openrouter/meta-llama/llama-3.3-70b-instruct`).
- **Actual vs Expected:**
  - **Actual:** `_convert_block` only checks top-level `"image" in block or "video" in block or "document" in block` and deep-copies `"toolResult"` untouched. Raw media bytes reach the media-less provider API and fail turns. (`_canonical_block` at lines 69-79 must also normalize nested `toolResult` media/placeholders so `canonical_prefix_hash` matches on switch-back.)
  - **Expected:** Recursively convert `image`/`video`/`document` items inside `toolResult["content"]` to placeholders when `allow_media=False`.

---

### 8. [MEDIUM] `SessionIndex` caches `_entries` for the whole process lifetime, silently wiping concurrent sessions and edits from other terminals

- **Locations:** `strands_code_cli/session/session_index.py:95-126, 132-255`
- **Trigger / Repro:** Terminal A starts session `A`; Terminal B starts session `B` (or renames/forgets); Terminal A finishes a turn or exits.
- **Actual vs Expected:** `_ensure_loaded()` never reloads `index.json` once cached, so Terminal A overwrites `index.json` with `{A}`, erasing session `B` (or clobbering `/rename`/`/forget`). Reload-and-merge under lock on mutating writes.

---

### 9. [MEDIUM] Stale `btw.cancel_targets` persists after a side-only cancel, causing a later main-turn Ctrl-C to report/target `[btw]`

- **Locations:** `strands_code_cli/loop/pump.py:501-528`, `strands_code_cli/loop/core.py:823-830`
- **Trigger / Repro:** During main + `/btw`, press Ctrl-C and pick **"Side answer"** (`("btw",)`). Once `/btw` is reaped and main continues, press Ctrl-C again.
- **Actual vs Expected:** Single-worker branch at `pump.py:501-513` doesn't clear `btw.cancel_targets`, so `_handle_turn_cancel_path` sees stale `("btw",)` and targets `btw.cancel_event` instead of `("main",)`.

---

### 10. [MEDIUM] `both_running` stays set when `/btw` outlives main, blocking Ctrl-C during `_drain_revise_rounds` follow-ups

- **Locations:** `strands_code_cli/loop/core.py:217-240, 454-460, 721-733, 1353-1360`, `strands_code_cli/loop/pump.py:366, 607-651`
- **Trigger / Repro:** Run `/memory revise`, submit slow `/btw` mid-turn (main finishes first), choose **"Iterate"**, then press Ctrl-C during the follow-up turn.
- **Actual vs Expected:** Turn SIGINT handler sees stale `both_running.is_set()` and skips `cancel_event.set()`, and `_invoke_single_worker` lacks `except KeyboardInterrupt: cancel_event.set()`, hanging until the un-cancelled follow-up finishes.

---

### 11. [MEDIUM] Failed Plan-mode turn still arms `mode.pending_plan = True` (`/approve` runs a non-existent plan)

- **Locations:** `strands_code_cli/loop/core.py:854-855, 1007-1009, 1413, 1430-1439`
- **Trigger / Repro:** Enter `/mode plan`, send an ask whose model call fails (`"Turn failed (...)"`), then run `/approve`.
- **Actual vs Expected:** `_run_routed_attachment_turn` returns `(current_model, True)` on `if failed:`, so `_finish_turn` calls `mode.note_plan_proposed()` even though the turn failed. Return `False` (or track `succeeded`) on failed turns.

---

### 12. [MEDIUM] Routed `/btw` side spawn to a media-less model fails to convert `image`/`video`/`document` blocks in forked history

- **Locations:** `strands_code_cli/loop/btw.py:186-205, 244-253, 576`, `strands_code_cli/loop/core.py:190-193`
- **Trigger / Repro:** Attach `@img.png` / `@doc.pdf` on a multimodal main model, then run `/btw <question>` routed to a media-less candidate.
- **Actual vs Expected:** `fork_btw_history()` deep-copies `image`/`video`/`document` blocks verbatim without checking `supports_media(target_model)`. Convert to placeholders when target lacks media support.

---

### 13. [MEDIUM] Corrupt non-numeric `fetched_at` in pricing cache files crashes `live_pricing` and `/cost` instead of failing soft

- **Locations:** `strands_code_cli/cost/live_pricing.py:335, 365-366, 483`, `strands_code_cli/cost/cost_context.py:839`
- **Trigger / Repro:** Put `{"fetched_at": null, "models": {}}` in `openrouter-models.json` or `{"fetched_at": "bad", "prices": {}}` in `bedrock-pricing-us-west-2.json` and call `openrouter_entry()`, `bedrock_live_price()`, `price_for()`, or `/cost table`.
- **Actual vs Expected:** Unhandled `TypeError`/`ValueError` from unguarded `float(...)`, violating fail-soft cache loading (compare `anthropic_models_cache` at `live_pricing.py:613-618`).

---

### 14. [MEDIUM] OpenRouter negative sentinel pricing (`"-1"` for `openrouter/auto`) parses as `-$1,000,000/1M`

- **Locations:** `strands_code_cli/cost/live_pricing.py:446-456`
- **Trigger / Repro:** OpenRouter returns `{"id": "openrouter/auto", "pricing": {"prompt": "-1", "completion": "-1"}, "context_length": 2000000}`.
- **Actual vs Expected:** Stored as `-1000000.0` in/out without `>= 0` and `math.isfinite` guard, skewing `/cost` and routing tie-breaks (`routing/core.py:202`).

---

### 15. [MEDIUM] `model/history.py` reasoning conversion edge bugs (`signature: None`, `text: None` crash, empty `content: []`)

- **Locations:** `strands_code_cli/model/history.py:121, 144-149, 231-240`
- **Trigger / Repro:**
  1. `{"reasoningContent": {"reasoningText": {"text": "thought", "signature": None}}}` on same-vendor switch -> `"signature" in reasoning_text` treats `None`/`""` as signed.
  2. `{"reasoningContent": {"reasoningText": {"text": None}}}` on cross-vendor switch -> crashes `.strip()` (`AttributeError`).
  3. Assistant message whose blocks all drop -> appends `{"role": "assistant", "content": []}`, rejected by `GeminiModel._format_request_content`.

---

### 16. [LOW] `SessionIndex.list_recent` crashes on non-string `updated_at` in corrupt `index.json`

- **Locations:** `strands_code_cli/session/session_index.py:178-182`
- **Trigger / Repro:** Corrupt `index.json` with one entry having `"updated_at": null` (or int) alongside a valid entry.
- **Actual vs Expected:** `sorted(...)` raises `TypeError: '<' not supported between instances of 'str' and 'NoneType'`. Coerce non-strings safely in the sort key.

---

## Verification Plan

- Add unit/integration regression tests in `tests/loop/`, `tests/cost/`, `tests/model/`, and `tests/session/` covering each fix.
- Run `uv run pytest tests/loop/ tests/cost/ tests/model/ tests/session/` plus `ruff`, `xenon`, `lint-imports`, and restricted-module checks.
