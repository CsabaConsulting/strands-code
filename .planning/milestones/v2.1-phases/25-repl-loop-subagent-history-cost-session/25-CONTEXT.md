# Phase 25: REPL Loop, Subagent, History, Cost & Session Stabilization - Context

**Gathered:** 2026-11-30
**Status:** Ready for planning
**Requirements:** `LOOP-07`, `LOOP-08`, `COST-03`, `HIST-01`, `SESS-02`
**Source Todo:** [.planning/todos/pending/2026-11-29-fix-loop-history-and-cost-bugs.md](../../todos/pending/2026-11-29-fix-loop-history-and-cost-bugs.md)

<domain>
## Phase Boundary

Resolve all 16 verified bugs (7 HIGH, 8 MEDIUM, 1 LOW) across the REPL loop, subagent lifecycle, `/btw` cancellation & flushing, turn-boundary memory review, binary-safe token estimation & compaction, fail-soft live pricing, cross-model/forked history conversion, and concurrent session index persistence (`LOOP-07`, `LOOP-08`, `COST-03`, `HIST-01`, `SESS-02`):

1. Per-invocation Monty REPL cleanup for parallel siblings and depth-2 nested subagents (`loop/subagent.py`).
2. `/btw` -> `subagent` cancel signal inheritance & deadlock-free `_close_loop_session` exit ordering (`loop/core.py`, `loop/subagent.py`, `policy/policy_gate.py`).
3. Completed `/btw` turns flushed to `agent.messages` and `/cost` on main-turn error/cancel, and cleared on `/clear` (`loop/pump.py`, `loop/core.py`).
4. Stale `btw.cancel_targets` cleared on single-worker interrupt and `both_running` cleared cleanly on exit / `_invoke_single_worker` cancel (`loop/pump.py`, `loop/core.py`).
5. Turn-boundary memory `revise` seeded cleanly from `proposal.body` + existing section, removing accepted proposals from `CurateQueue`, and failed Plan-mode turns not arming `mode.pending_plan` (`loop/memory_review.py`, `loop/core.py`).
6. Binary-safe `estimate_messages_tokens()` excluding raw binary `bytes` inside `toolResult["content"]`, Bedrock-safe `compact_messages()` alternation + re-grounding, and fail-soft `fetched_at` + negative `"-1"` sentinel rejection across pricing caches (`cost/cost_context.py`, `cost/live_pricing.py`).
7. Nested `toolResult` media conversion & `canonical_prefix_hash()` parity, reasoning conversion edge bugs (`signature: None`, `text: None`, empty messages), and `/btw` fork media conversion (`model/history.py`, `loop/btw.py`, `loop/core.py`).
8. Concurrency-safe `SessionIndex` lock + reload-merge writes and safe non-string `updated_at` handling in `list_recent()` (`session/session_index.py`).

Bugs and enhancements in `Phase 26`..`Phase 29` remain explicitly out of scope for Phase 25.
</domain>

<decisions>
## Implementation Decisions

### `D-01` (`LOOP-07`) — Subagent Monty Lifetime, `/btw` Cancel/Exit Ordering, Pending Flush & Flag Hygiene
- **`loop/subagent.py` per-invocation child tracking:**
  - Track and close only the specific child agent(s) owned by the finishing `stream()` invocation (so concurrent parallel siblings and depth-2 nested subagents keep their live Monty `python_repl` sessions isolated instead of wiping shared `built_children`).
  - Preserve `tool._close_children` for loop teardown cleanup.
- **`/btw` subagent cancel inheritance & deadlock-free shutdown (`loop/subagent.py`, `policy/policy_gate.py`, `loop/core.py`):**
  - Subagents spawned under a `/btw` parent inherit the `"btw"` cancel signal from the parent's registered gate/broker tag so side-only Ctrl-C and session exit abort gated child approvals immediately.
  - `_close_loop_session` exits `session_pump` / cancels pending broker approval waits *before* calling `side_pool.shutdown(wait=True)` so queued `/btw` child approvals cannot deadlock exit.
- **Pending `/btw` flush & `/clear` hygiene (`loop/pump.py`, `loop/core.py`):**
  - Flush completed `btw.pending` entries into `agent.messages` and `session_turns` (and invoke usage recording) even when the main turn raises an error or is cancelled (`KeyboardInterrupt`).
  - Clear `btw.pending` (and stale side state) when `/clear` wipes session history.
- **Cancel-flag hygiene (`loop/pump.py`, `loop/core.py`):**
  - Clear `btw.cancel_targets = ()` on the single-worker interrupt branch (`pump.py:501-513`).
  - Clear `both_running` when `_pump_parallel` unwinds and catch `KeyboardInterrupt` in `_invoke_single_worker` to call `cancel_event.set()` during `_drain_revise_rounds` follow-ups.

### `D-02` (`LOOP-08`) — Turn-Boundary Memory Revise & Failed Plan-Mode Turn Hygiene
- **`loop/memory_review.py:_arm_revise_from_review` seed text:**
  - Use `proposal.body` when the section does not yet exist or is empty in `MEMORY.md`, or combine existing `MEMORY.md` section text + clearly labeled proposed draft when the section already exists.
  - Reject empty revise instructions consistently across boundary revise and `/memory revise` (fail closed, keeping the proposal pending).
- **`CurateQueue` resolution lifecycle (`loop/core.py`, `loop/memory_review.py`):**
  - Keep the proposal pending in `CurateQueue` while the revise round is armed and during `iterate` rounds; remove/resolve it from `CurateQueue` **only when the user accepts** the revision in `consume_revise_turn` (revert, cancel, or turn failure leaves the proposal pending).
- **Plan-mode turn failure (`loop/core.py`):**
  - `_run_routed_attachment_turn` returns `(current_model, False)` on `if failed:` so `_finish_turn` never sets `mode.pending_plan = True` after a failed Plan-mode turn.

### `D-03` (`COST-03`) — Binary-Safe Token Estimation, Bedrock-Safe Compaction & Fail-Soft Pricing
- **`cost/cost_context.py:_block_chars` structural `toolResult` accounting:**
  - Walk `toolResult["content"]` structurally — count `text` and `json` payloads normally, and exclude raw binary `bytes` payloads (`0` chars for `image`/`video`/`document` binary data, matching existing top-level `_block_chars` behavior).
- **`cost/cost_context.py:compact_messages` Bedrock Converse alternation & re-grounding:**
  - When `recent` begins with `role: "user"`, merge the summary text block into `recent[0]["content"]` (prepending before existing blocks) instead of emitting consecutive `[user (summary), user (recent[0])]` messages.
  - When `_last_real_user_text(messages)` was trimmed into `old` and `new_messages` ends on `role: "assistant"`, fold `last_user_text` into the summary text block at the top of `new_messages` instead of appending a dangling trailing `role: "user"` message, preserving re-grounding without breaking Bedrock Converse turn alternation.
- **Horizontal backport of pricing cache fail-soft & negative sentinel guards (`cost/live_pricing.py`, `cost/cost_context.py`):**
  - Guard `float(payload.get("fetched_at", 0))` with `(TypeError, ValueError)` + `math.isfinite` across `_bedrock_cache`, `_openrouter_cache`, `bedrock_live_price`, and `_append_bedrock_table_section`, matching `anthropic_models_cache` (`live_pricing.py:613-618`).
  - Reject negative or non-finite prices (`>= 0` and `math.isfinite`) across OpenRouter (`_models_entries`), LiteLLM (`_parse_litellm_entry`), and Bedrock (`bedrock_live_price`), preserving valid `window` on partial entries (e.g., `openrouter/auto` retains its context window with pricing omitted, matching `_parse_litellm_entry` parity).

### `D-04` (`HIST-01`) — Nested `toolResult` Media Conversion, Reasoning Edge Cases & `/btw` Fork Parity
- **`model/history.py` conversion & hashing:**
  - Recursively convert nested `image`/`video`/`document` blocks inside `toolResult["content"]` via `_media_placeholder_block(...)` when `media_ok=False`, and mirror nested `toolResult` media/placeholder normalization in `_canonical_block()` so `canonical_prefix_hash()` stays invariant across switch-back.
  - Treat `reasoningText["signature"]` as signed only when `isinstance(sig, str) and bool(sig.strip())`; coerce non-string `reasoningText.get("text")` (such as `None`) safely to `""` before `.strip()`.
  - When every block in a converted message drops, omit the empty message and merge any resulting adjacent same-role content lists so strict `user`/`assistant` alternation holds across Bedrock, Anthropic, and Gemini (matching `fork_btw_history`).
- **`loop/btw.py` fork media conversion:**
  - Extend `fork_btw_history()` (and callers in `loop/btw.py` / `loop/core.py`) to accept `allow_media: bool = True` (or resolved target capability) and convert top-level + nested `toolResult["content"]` media blocks to placeholders when the side target lacks media support.

### `D-05` (`SESS-02`) — Concurrency-Safe `SessionIndex` & Safe `updated_at` Sorting
- **`session/session_index.py` locked reload-and-merge writes:**
  - Coordinate all mutating operations (`mint`, `ensure`, `rename`, `update_title`, `set_model`, `forget`) with a POSIX advisory lock (`fcntl.flock(LOCK_EX)` on sibling `index.lock` in `self.root`, `0o600` mode, symlink-refused via `refuse_symlink`, with clean no-op fallback when `fcntl` is unavailable on non-POSIX).
  - Inside the lock, reload fresh `index.json` state from disk, apply the single-entry mutation onto the reloaded map, and persist via `atomic_write_text` so concurrent terminals cannot clobber sessions, renames, or model selections.
- **`list_recent()` resilience:**
  - Coerce non-string `updated_at` values to `""` in the sort key so corrupt `index.json` entries never crash with `TypeError`.

### Agent's Discretion
- Exact helper extraction, lock context-manager structure, and function decomposition across `loop/`, `policy/`, `cost/`, `model/`, and `session/` as long as `xenon --max-absolute B` (`CC <= 10`) and all 5 `import-linter` contracts remain green.
</decisions>

<specifics>
## Specifics & Hygiene Gates

- Maintain `D-24`: zero modifications to `strands_code_agent/`.
- Restricted-module hygiene (`tests/cost/test_cost_context.py`): zero `os.environ` / `os.getenv` tokens and zero unnegated `"budget"`, `"enforce"`, `"quota"`, or `"halt"` substrings across restricted `cost/`, `model/`, `dispatch/`, and `loop/` modules.
- Static CI gates: `uv run --group dev ruff check`, `uv run --group dev ruff format --check`, `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts` (`CC <= 10`), `uv run --group dev lint-imports` (`5/5`), and `uv lock --check`.
- On Phase 25 completion, archive `.planning/todos/pending/2026-11-29-fix-loop-history-and-cost-bugs.md` to `.planning/todos/done/` and update `STATE.md`.
</specifics>

<canonical_refs>
## Canonical References

- `.planning/todos/pending/2026-11-29-fix-loop-history-and-cost-bugs.md` — Exact `file:line` triggers and expectations for all 16 findings
- `.planning/INVARIANTS.md` & `GEMINI.md` — Horizontal Backport Rule, Persisted Config & Cache Rules (§ 3D), and static CI gates (§ 4)
- `strands_code_cli/loop/subagent.py` — `_attach_child_gate`, `build_cli_subagent`, `_wrap_subagent_cleanup`
- `strands_code_cli/loop/core.py` & `strands_code_cli/loop/pump.py` — `_close_loop_session`, `_pump_handle_interrupt`, `_pump_collect_result`, `_run_routed_attachment_turn`, `_finish_turn`
- `strands_code_cli/loop/btw.py` & `strands_code_cli/policy/policy_gate.py` — `fork_btw_history`, `cancel_for`, `_broker.request`
- `strands_code_cli/loop/memory_review.py` & `strands_code_cli/memory/memory_modes.py` — `review_memory_queue`, `consume_revise_turn`, `_make_arm_revise`, `CurateQueue`
- `strands_code_cli/cost/cost_context.py` & `strands_code_cli/cost/live_pricing.py` — `_block_chars`, `estimate_messages_tokens`, `compact_messages`, `_append_bedrock_table_section`, `_bedrock_cache`, `_openrouter_cache`, `_models_entries`, `bedrock_live_price`, `_parse_litellm_entry`
- `strands_code_cli/model/history.py` — `_canonical_block`, `canonical_prefix_hash`, `_convert_reasoning_block`, `_convert_block`, `convert_history`
- `strands_code_cli/session/session_index.py` — `SessionIndex` (`_ensure_loaded`, `_save`, `mint`, `ensure`, `list_recent`, `forget`, `rename`, `set_model`, `update_title`)
</canonical_refs>

<deferred>
## Deferred Ideas

- Fixed constant token charges per media block (vs 0-char raw binary exclusion) and Phase 26–29 fixes/enhancements (`sandbox/providers.py`, `memory/skills.py`, `/route setup`, same-model effort application, declarative capabilities, and vSR-inspired smart routing) remain explicitly out of scope for Phase 25.
</deferred>

---

*Phase: 25-repl-loop-subagent-history-cost-session*
*Context gathered: 2026-11-30*
