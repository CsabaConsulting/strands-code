---
status: complete
phase: 25-repl-loop-subagent-history-cost-session
source:
  - 25-01-SUMMARY.md
  - 25-02-SUMMARY.md
  - 25-03-SUMMARY.md
started: 2026-11-30T08:37:00Z
updated: 2026-11-30T10:29:00-08:00
head: 09f3ecc
---

## Current Test

[testing complete]

## Tests

### 1. LOOP-07 — Subagent Monty Isolation, `/btw` Cancel Inheritance, Deadlock-Free Exit & `/btw` Flush/Wipe
expected: Parallel sibling and depth-2 nested subagents keep isolated Monty REPL sessions; `/btw`-spawned `subagent` children inherit the `"btw"` cancel signal so side-only Ctrl-C and session exit (`_close_loop_session`) abort gated approvals without deadlocking; completed `/btw` turns flush to `agent.messages` & `/cost` on main-turn error/cancel and wipe cleanly on `/clear` (even when an outliving `/btw` future is still in-flight or queued); and stale `btw.cancel_targets` / `both_running` reset cleanly.
result: pass
evidence: Passed on HEAD 09f3ecc (99 passed, 58 deselected across tests/entry/test_subagent.py, tests/policy/test_policy_gate.py, tests/loop/test_btw.py, tests/loop/test_loop_cancel.py). Pre-check caught and closed in-flight outliving /btw leakage & spawn_queue persistence across /clear in loop/core.py:580-596, loop/btw.py:373-388, and loop/pump.py:180-217; live Probe 9 verified agent.messages == [], btw.cancel_event.is_set() == True, and spawn_queue.empty() == True after /clear.

### 2. LOOP-08 — Boundary Memory `revise` Seeding, Accept-Only Queue Removal & Failed Plan-Mode Guard
expected: Turn-boundary memory `revise` seeds from `proposal.body` when the section is new/empty or combines existing `MEMORY.md` text + proposed draft when present, rejects empty instructions, resolves/removes proposals from `CurateQueue` only when accepted in `consume_revise_turn` (keeping them on revert/cancel/turn failure), and failed Plan-mode turns leave `mode.pending_plan = False` so `/approve` does not execute a non-existent plan.
result: pass
evidence: Passed on HEAD 09f3ecc (114 passed across tests/memory/test_memory_curate.py and tests/loop/test_plan_cancel.py). Live adversarial probe verified whitespace instruction "   \t  " fails closed without arming, proposal.body seeds when section is absent, iterate retains proposal_id and pending status, OSError on apply_fn preserves pending proposal, and accept removes it from CurateQueue.

### 3. COST-03 — Binary-Safe Token Estimation, Bedrock-Safe Compaction & Fail-Soft Live Pricing
expected: `estimate_messages_tokens()` counts `0` chars for raw binary `bytes` inside `toolResult["content"]` and handles `reasoningText: None` / `text: None` without crashing; `compact_messages()` preserves strict alternating `user`/`assistant` turns for `BedrockModel._format_bedrock_messages` (merging leading `user` summaries and top-folding trimmed `last_user_text`); and `live_pricing` / `price_table()` fail soft on corrupt non-numeric/`bool` `fetched_at` and reject negative `"-1"` sentinel prices while preserving valid `window` on partial entries like `openrouter/auto`.
result: pass
evidence: Passed on HEAD 09f3ecc (197 passed, 1 deselected across tests/cost/). Live adversarial probe verified 1.5 MB+ binary toolResult/redactedContent + reasoningText: None estimates 9 tokens (with _reasoning_block_chars guard from 09f3ecc), double compaction validated through real BedrockModel._format_bedrock_messages -> ['user', 'assistant'] with trimmed ask n10 folded at top, and -1/nan/inf/bool sentinel pricing rejected while preserving window: 2000000.0 on openrouter/auto.

### 4. HIST-01 & SESS-02 — Nested/Fork Media Conversion, Reasoning/Alternation Edges & Locked `SessionIndex`
expected: `convert_history()` recursively converts nested `image`/`document`/`video` blocks inside `toolResult["content"]` to placeholders with `canonical_prefix_hash()` switch-back invariance, treats whitespace/`None` signatures and blank/`None` `redactedContent` as unsigned/droppable, handles `text: None`, omits empty messages with same-role gap merging, and `fork_btw_history()` converts media for media-less targets; `SessionIndex` coordinates mutating writes under symlink-refused `fcntl.flock` `index.lock` + reload-merge across terminals and tolerates non-string `updated_at` in `list_recent()`.
result: pass
evidence: Passed on HEAD 09f3ecc (49 passed, 235 deselected across tests/model/test_model_switch.py, tests/session/test_session_index.py, tests/loop/test_btw.py). Live adversarial probes verified nested toolResult image/document placeholder conversion & canonical_prefix_hash() invariance, fork_btw_history(..., allow_media=False), _has_redacted_content empty/null filtering (from 09f3ecc), SessionIndex symlink refusal on index.lock, safe list_recent() sorting with None/list updated_at, and real 2-process concurrent SessionIndex stress test preserving all 21/21 sessions under fcntl.flock.

## Summary

total: 4
passed: 4
issues: 0
pending: 0
skipped: 0

## Gaps

- Resolved pre-UAT via `09f3ecc` (`cost/cost_context.py:938-958`, `model/history.py:153-186`, `loop/btw.py:373-388`, `loop/core.py:580-596`, `loop/pump.py:180-217`) after Adversarial Pre-Check Loop caught `reasoningText: None` `AttributeError` in `estimate_messages_tokens()`, `redactedContent: None`/empty round-trip in `_convert_reasoning_block()`, and outliving `/btw` future leakage past `/clear`.
