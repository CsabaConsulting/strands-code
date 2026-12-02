# Phase 25 Plan Check

**Phase:** `25-repl-loop-subagent-history-cost-session`
**Plans Checked:** `25-01-PLAN.md`, `25-02-PLAN.md`, `25-03-PLAN.md`, `25-VALIDATION.md`
**Verdict:** `ISSUES_FOUND` *(0 blockers, 0 warnings, 3 info — advisory only, no revision required)*

---

## Summary Verification Table

| Dimension / Check | Scope | Result | Verified Evidence |
|---|---|---|---|
| **1. Requirement Coverage** | `LOOP-07`, `LOOP-08`, `COST-03`, `HIST-01`, `SESS-02`, 16 todo bugs | **PASS** | `25-01-PLAN.md` claims `COST-03`, `SESS-02` (bugs #5, #6, #8, #13, #14, #16); `25-02-PLAN.md` claims `HIST-01` (bugs #7, #12, #15); `25-03-PLAN.md` claims `LOOP-07`, `LOOP-08` (bugs #1, #2, #3, #4, #9, #10, #11). All 16 findings in `.planning/todos/pending/2026-11-29-fix-loop-history-and-cost-bugs.md` are mapped to concrete tasks and tests. |
| **2. Context Compliance (`D-01`..`D-05`) & Scope Reduction** | `25-CONTEXT.md` | **PASS** | All 5 locked decisions (`D-01`..`D-05`) are planned at full scope with zero scope reduction (`"v1"`, placeholders, or deferrals). Deferred items (`Phases 26–29`, fixed token charges per media block) remain excluded. |
| **3. Task Completeness, `must_haves` & `<threat_model>`** | `25-01` (3 tasks), `25-02` (2 tasks), `25-03` (4 tasks) | **PASS** | Every task has `<files>`, `<read_first>`, `<action>`, `<verify><automated>`, and `<done>` (with `<behavior>` on all TDD implementation tasks). All 3 plans declare user-observable `must_haves` (`truths`, `artifacts`, `key_links`) and STRIDE `<threat_model>` registers. |
| **4. Dependencies & Wave Disjointness** | Wave 1 (`25-01`, `25-02`) -> Wave 2 (`25-03`) | **PASS** | Wave 1 plans (`25-01`, `25-02`, both `depends_on: []`) modify strictly disjoint source and test files (`cost/*` + `session/*` + `tests/cost/*` + `tests/session/*` vs `model/history.py` + `loop/btw.py` + `tests/model/test_model_switch.py` + `tests/loop/test_btw.py`), with zero undeclared coupling. Wave 2 (`25-03`) cleanly sets `depends_on: ["25-01", "25-02"]`. |
| **5. Existing Test Contracts** | `tests/cost/`, `tests/session/`, `tests/model/`, `tests/loop/`, `tests/entry/`, `tests/policy/`, `tests/memory/` | **PASS** | Preserves `tests/cost/test_cost_context.py:797-809, 1714-1731` (`compact_messages` pair-atomicity & top-level media bytes), `tests/cost/test_live_pricing.py:926-945` (`_parse_litellm_entry` `"bad"` -> `None`), `tests/model/test_model_switch.py:578` (explicitly updated to `assert dropped == []`), `tests/memory/test_memory_curate.py:498, 793` (`L498` preserved, `L793` updated for `curate_queue=curate_queue`), `tests/policy/test_codeact.py:1263-1279` (no `swap_for_code_turn`/`restore_after_turn`/`stint` in `_pump_parallel`), `tests/entry/test_subagent.py:567` (2-arg `_wrap_subagent_cleanup` compatibility), and `tests/loop/test_loop_cancel.py:336-346, 403-405` (9-positional-arg `_close_loop_session` compatibility). |
| **6. `D-03` / `D-05` Edge Cases (`25-01`)** | `cost_context.py`, `live_pricing.py`, `session_index.py` | **PASS** | `_tool_result_chars` excludes binary `bytes` (`image`/`video`/`document`) while counting `text`/`json`; `compact_messages` merges summary into `recent[0]` when `recent[0]["role"] == "user"` and folds `last_user_text` into top summary block when trimmed; `_parse_fetched_at` / `valid_nonneg_price` harden Bedrock/OpenRouter/LiteLLM/Anthropic caches while preserving `window` on `openrouter/auto`; `SessionIndex` locks via `fcntl.flock(LOCK_EX)` on `index.lock` (`0o600`, `refuse_symlink`, `O_NOFOLLOW`, non-POSIX fallback), reloads inside lock across all 6 mutators, and coerces non-string `updated_at` in `list_recent()`. |
| **7. `D-04` Edge Cases (`25-02`)** | `model/history.py`, `loop/btw.py` | **PASS** | `convert_media_block` + `_canonical_tool_result` convert nested `toolResult["content"]` media blocks with `canonical_prefix_hash()` parity; `_convert_reasoning_block` checks `isinstance(sig, str) and bool(sig.strip())` and coerces `text` to `""` when non-`str`; `convert_history` drops empty messages and merges adjacent same-role content lists; `fork_btw_history` + `build_btw_agent` share `convert_media_block` when `supports_media(target_id)` is `False`. |
| **8. `D-01` / `D-02` Edge Cases (`25-03`)** | `subagent.py`, `policy_gate.py`, `pump.py`, `memory_review.py`, `memory_modes.py`, `core.py` | **PASS** | Upstream `strands_harness/tools/subagent.py:523-593` runs `self._builder(spec)` and `child.stream_async(...)` inside the same `async def stream(...)` context, so `ContextVar` `active_slot` + `in_flight_ids` safely isolate parallel siblings and depth-2 nested subagents; `PolicyGateHandler.cancel_tag_for` propagates `"btw"` cancel signals and `_close_loop_session` signals `session_cancel` + exits `session_pump` before `side_pool.shutdown(wait=True)`; `flush_btw_history` + `_flush_pending_btw_usage` + `/clear` wipe prevent lost/leaked `/btw` turns; `ReviseState.proposal_id` + `CurateQueue.resolve_revised` resolve only on accept; `_run_routed_attachment_turn` returns `(current_model, False)` on `if failed:`. |
| **9. Architecture, Complexity & Restricted-Module Hygiene** | `import-linter`, `radon`/`xenon`, `tests/cost/test_cost_context.py:1058-1140`, `D-24` | **PASS** | `lint-imports` baseline is `5 kept, 0 broken`; `loop/btw.py -> model/history.py, model_switch.py` is strictly downward; `loop/pump.py` never imports `loop/core.py`. Live `radon cc` confirms current hotspots (`bedrock_live_price` 10, `_append_bedrock_table_section` 9, `_convert_fork_block` 10, `_configure_btw_agent` 10, `_attach_child_gate` 10, `_pump_handle_interrupt` 10, `_pump_parallel` 9, `review_memory_queue` 9, `_run_turn_attempts` 9) all have helper extractions planned (`CC <= 8`). Zero `os.environ`/`os.getenv` or forbidden budget/enforcement tokens in restricted modules. `strands_code_agent/` untouched (`D-24`). |
| **10. Validation & Path Resolvability** | `25-VALIDATION.md`, `<verify>` commands | **PASS** | All referenced source/test paths exist on `HEAD` and all `<automated>` verification commands are read-only `pytest`, `ruff`, `xenon`, `lint-imports`, `uv lock --check`, and `git diff` gates matching `25-VALIDATION.md`. |

---

## Findings

### Advisories (info)

**1. [key_links_planned / edge_case] `_btw_target_id` fallback when `create_harness` test doubles omit `agent.model`**
- **Plan:** `25-02`
- **Task:** `2`
- **Required property:** `_btw_target_id(raw_model, resolved_model)` resolves the target model id even when `create_harness` is monkeypatched to return a `SimpleNamespace()` without `.model` (as in `tests/loop/test_btw.py:618-620`) while `kwargs["model"]` holds a `Model` double.
- **Evidence:** `25-02-PLAN.md` Task 2 defines `_btw_target_id(raw_model, resolved_model)` as returning `raw_model if isinstance(raw_model, str) else model_id_of(resolved_model, "")`. If a test monkeypatches `create_harness` to return `SimpleNamespace()` (no `.model`) and passes a pre-resolved routed `Model` double in `parent_kwargs["model"]`, `resolved_model` is `None` and `target_id` evaluates to `""`, leaving `allow_media = True`.
- **Example fix (non-binding):** Fall back to `model_id_of(resolved_model, "") or model_id_of(raw_model, "")` in `_btw_target_id`.

**2. [key_links_planned / edge_case] Second Ctrl-C during `_pump_drain_side_for_cancel` in `loop/pump.py`**
- **Plan:** `25-03`
- **Task:** `2`
- **Required property:** Any previously completed `btw.pending` entries from the same turn still flush into `agent.messages` if a second `KeyboardInterrupt` fires inside `_pump_drain_side_for_cancel` (`loop/pump.py:458`).
- **Evidence:** In `25-03-PLAN.md` Task 2, `flush_btw_history(agent, btw)` is placed in `_pump_collect_result`'s `finally:` and `_pump_parallel`'s `except KeyboardInterrupt:` unwind branch (`L645`). Because `_pump_handle_interrupt` runs inside that `except KeyboardInterrupt:` handler, a second `KeyboardInterrupt` raised by `_pump_drain_side_for_cancel` (`L458`) bypasses the post-`_pump_handle_interrupt` lines in `_pump_parallel`.
- **Example fix (non-binding):** Either call `flush_btw_history(agent, btw)` in `_pump_drain_side_for_cancel`'s `except KeyboardInterrupt:` / `_pump_parallel`'s `finally:` (with idempotent flushed-entry tracking so `_pump_collect_result` does not double-append), or wrap `_pump_handle_interrupt` in `_pump_parallel` so `flush_btw_history` runs on re-raise.

**3. [task_completeness / edge_case] Reject `bool` in `_parse_litellm_entry` rate and `window` checks**
- **Plan:** `25-01`
- **Task:** `2`
- **Required property:** `_parse_litellm_entry` rejects `bool` values alongside non-numeric/negative/non-finite inputs for both rates and `max_input_tokens`, matching `_parse_openrouter_entry` parity.
- **Evidence:** `25-01-PLAN.md` Task 2 explicitly guards `not isinstance(window, bool)` and `valid_nonneg_price` (rejecting `bool`) in `_parse_openrouter_entry`, whereas the `_parse_litellm_entry` step (`L149`) writes `float(raw[src_key])` and `isinstance(window, (int, float))` without mentioning `bool` exclusion.
- **Example fix (non-binding):** Reject `isinstance(val, bool)` in `_parse_litellm_entry` rate and `max_input_tokens` parsing.

---

## Structured Issues

```yaml
issues:
  - plan: "25-02"
    dimension: "key_links_planned"
    severity: "info"
    required_property: "_btw_target_id resolves non-str routed Model doubles even when mocked create_harness returns an agent without .model"
    description: "Task 2 defines _btw_target_id(raw_model, resolved_model) as raw_model if str else model_id_of(resolved_model, ''); if create_harness is monkeypatched to SimpleNamespace() without .model and parent_kwargs['model'] is a Model object, resolved_model is None and allow_media defaults to True."
    task: 2
    fix_hint: "Return raw_model if isinstance(raw_model, str) else (model_id_of(resolved_model, '') or model_id_of(raw_model, ''))."
  - plan: "25-03"
    dimension: "key_links_planned"
    severity: "info"
    required_property: "Completed btw.pending entries flush to agent.messages even if a second KeyboardInterrupt occurs inside _pump_drain_side_for_cancel"
    description: "Task 2 calls flush_btw_history in _pump_collect_result finally and in _pump_parallel's except KeyboardInterrupt branch after _pump_handle_interrupt returns; a second KeyboardInterrupt inside _pump_drain_side_for_cancel propagates out of _pump_handle_interrupt and skips that post-call flush."
    task: 2
    fix_hint: "Flush idempotently in _pump_parallel's finally (or before re-raising from _pump_drain_side_for_cancel) as well as _pump_collect_result."
  - plan: "25-01"
    dimension: "task_completeness"
    severity: "info"
    required_property: "_parse_litellm_entry rejects bool values on rate fields and max_input_tokens identically to _parse_openrouter_entry"
    description: "Task 2 guards bool in _parse_openrouter_entry and valid_nonneg_price, while the _parse_litellm_entry prose mentions float(raw[src_key]) and isinstance(window, (int, float)) without explicitly excluding bool."
    task: 2
    fix_hint: "Check not isinstance(val, bool) on raw[src_key] and max_input_tokens in _parse_litellm_entry."
```

## Recommendation

0 blocker(s), 0 warning(s), 3 info. Advisory only — no revision required; ready for `/gsd-execute-phase 25`.
