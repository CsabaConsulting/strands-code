---
phase: 29-smart-routing-economics-escalation-1-rtt-decisions
verified: 2026-12-02T06:20:00Z
head: bd6776b
status: passed
score: 13/13 must-haves verified
behavior_unverified: 0
overrides_applied: 0
requirements_verified:
  - ROUTE-08
  - ROUTE-09
  - ROUTE-10
decisions_verified:
  - D-01
  - D-02
  - D-03
  - D-04
  - D-05
---

# Phase 29: Smart Routing Economics, Escalation & 1-RTT Decisions Verification Report (`ROUTE-08`, `ROUTE-09`, `ROUTE-10`)

**Phase Goal:** Make routing session-aware via prefix-cache SAAR economics and privacy-safe multi-turn escalation metadata, and collapse model + effort selection into a single 1-RTT decision call while honoring all `docs/ROUTING.md` / vSR guardrails (`ROUTE-08`, `ROUTE-09`, `ROUTE-10`).
**Verified on `HEAD`:** `bd6776b` (`29-01`: `35935b9`, `29-02`: `362fb63`, `29-03`: `bd6776b`)
**Status:** `passed` (`3/3` Roadmap Success Criteria, `13/13` Plan Must-Have Truths, `3/3` Requirements, `5/5` Locked Decisions, `8/8` Threat Mitigations, `8/8` Full CI Gates)
**Re-verification:** No — initial verification

---

## Goal Achievement

### Roadmap Success Criteria (`ROADMAP.md`)

| # | Success Criterion | Status | Codebase & Live Verification Evidence |
|---|---|---|---|
| 1 | `gate_model()` and `route_cost_delta()` incorporate prefix-cache locality (`cache_prices_for()`, accumulated `agent.messages` token count, and prompt-cache TTL decay via `last_turn_monotonic`), favoring `current_model` on near-ties and applying optional `switch_margin` hysteresis on warm contexts without violating restricted-module hygiene. | ✓ VERIFIED | `strands_code_cli/routing/questions.py:21-43,199-286` defines `WARM_CACHE_TTL_SECONDS = 300.0`, `WARM_CACHE_MIN_TOKENS = 4096`, `is_warm_prefix_cache()`, `_turn_cost_estimate()`, history-aware `route_cost_delta()`, and `format_routed_line(..., context_tokens, warm)`. `strands_code_cli/routing/strategy.py:49-63,120-132,371-385` adds `DEFAULT_SWITCH_MARGIN = 0.0`, `"switch_margin"` in `_TOP_LEVEL_KEYS`, `RoutingStrategy.switch_margin`, and `_parse_knob()` validation. `strands_code_cli/routing/validate.py:391-413` validates `switch_margin` in `0.0..1.0`. `strands_code_cli/routing/core.py:224-416,895-912` implements `_is_warm_saar()`, `_effective_candidate_cost()` (`cost_for(..., cache_read_tokens=..., cache_write_tokens=...)` backed by `cost/cost_context.py:354-402` `cache_prices_for()`), `_warm_switch_margin_hold()`, `_saar_tie_winner()`, `gate_model()`, and `_gate_from_signals()`. `tests/cost/test_cost_context.py` restricted-module hygiene passes (`154 passed`). |
| 2 | `build_decision_state()` carries lightweight non-history turn-outcome signals (`prev_model`, `prev_effort`, `prev_turn_failed`, `consecutive_failures`) so short correction/retry asks escalate appropriately without sending conversation transcripts, tool results, or file contents. | ✓ VERIFIED | `strands_code_cli/routing/questions.py:45-68` (`build_decision_state()`) omits all `prev_*` keys when `prev_model is None` (Turn 1) and emits strictly `{ask, directives, side, prev_model[:200], prev_effort[:50]|None, prev_turn_failed, consecutive_failures}` thereafter — zero chat history, tool outputs, or file bytes. `strands_code_cli/routing/core.py:697-714,750,1220` forwards `signals.prev_*` / `consecutive_failures` via `_state_from_signals()`. `strands_code_cli/loop/routing_hook.py:123-194,374-410,706-749` and `strands_code_cli/loop/core.py:160-216,218-269,667-694,1085-1177,1262-1308,1356-1388,1473-1502,1562-1589` maintain `st["turn_outcome"]`, leave attachment holds untouched, increment `consecutive_failures` only on `failed=True` main turns, reset on success / `/clear` / manual `/model`, and pass a read-only `_snapshot_turn_outcome()` copy into `/btw`. |
| 3 | Multi-candidate routing sends `pick_model` + canonical `pick_effort` in 1 RTT across all 5 `DecisionModel` engines (snapping/validating against the picked candidate's `levels`, falling back to a 2nd call only when needed for non-standard level sets, and handling per-question uncertainty on `llm` so uncertain effort does not discard a confident model pick), with `docs/ROUTING.md` and `README.md` resynced and all `v2.1` todos archived. | ✓ VERIFIED | `strands_code_cli/routing/transports.py:614-673,727-745,809-947,964-975` enforces per-question `allow_unlisted_choices` (`frozenset({"pick_effort"})`, fail-closed on `(str, bytes)` / non-collections) and preserves per-question `Uncertain` (`{"type": "uncertain", "reason": ...}`) when `pick_model` committed while holding when `pick_model` or all questions are `Uncertain`. `strands_code_cli/routing/questions.py:105-178` defines `CANONICAL_EFFORT_ORDER`, `CANONICAL_EFFORT_SET`, `ordered_union_effort_levels()`, `build_unified_effort_question()`, `project_effort_probabilities()`, and `snap_effort_choice()`. `strands_code_cli/routing/core.py:791-888,1221-1235` sends `{pick_model, pick_effort}` in 1 RTT across all 5 engines (omitting `pick_effort` when all survivors have `<= 1` level), projects/snaps onto `candidate.levels`, falls back to scoped Call 2 `_decide_effort()` only for custom levels / missing / invalid / zero-overlap / `Uncertain` effort, and applies `_safe_default_effort()` when `llm` Call 2 is `Uncertain`. `docs/ROUTING.md:13-92,176-188,250-254` and `README.md:109-111` are synced, and `.planning/todos/pending/` is empty with the vSR todo archived at `.planning/todos/done/2026-11-29-vsr-inspired-routing-and-effort-enhancements.md`. |

### Observable Truths (`29-01`, `29-02`, `29-03` Plan `must_haves`)

| # | Truth | Status | Evidence |
|---|---|---|---|
| 1 | `is_warm_prefix_cache()` returns `True` iff `0.0 <= now - last_turn_monotonic <= 300.0` AND `estimate_messages_tokens(agent.messages) >= 4096`; cold/small sessions keep raw catalog tie-breaks and single-ask `route_cost_delta()` (`D-01`, `D-02`). | ✓ VERIFIED | `routing/questions.py:21-43,222-254`; `loop/routing_hook.py:123-194`; `tests/routing/test_routing.py:3835-3886`. |
| 2 | When warm (`D-01`), `gate_model()` applies SAAR cache-sticky near-tie economics via `cost_for(..., cache_read_tokens=...)` vs `cost_for(..., cache_write_tokens=...)` (backed by `cache_prices_for()`), and `route_cost_delta()` prices accumulated history read vs cold-switch write (`D-02`). | ✓ VERIFIED | `routing/core.py:224-256,288-379`; `routing/questions.py:199-254`; `cost/cost_context.py:354-402`; `tests/routing/test_routing.py:3851-3942`. |
| 3 | `switch_margin` is accepted in `_TOP_LEVEL_KEYS`, parsed in `0.0..1.0` via `_parse_knob(..., 'switch_margin', 0.0)` (default `0.0`), and validated in `/route validate`; when `switch_margin > 0.0` on a warm session and `current_model` is in surviving `probabilities`, switching away requires `top_prob - current_prob > switch_margin` else `current_model` is held with a warm-cache diagnostic note (`D-02`). | ✓ VERIFIED | `routing/strategy.py:49-63,130,379-383`; `routing/validate.py:394-412`; `routing/core.py:258-286,400-408`; `tests/routing/test_routing_strategy.py:2215-2280`; `tests/routing/test_routing.py:3943-3976`. |
| 4 | `build_decision_state()` omits all `prev_*` keys on Turn 1 (`prev_model is None`) and emits strictly `{ask, directives, side, prev_model, prev_effort, prev_turn_failed, consecutive_failures}` once a prior main turn exists — never sending chat history, tool results, or file contents (`D-03`). | ✓ VERIFIED | `routing/questions.py:45-68`; `routing/core.py:697-714`; `tests/routing/test_routing.py:3977-4053`. |
| 5 | `loop/core.py` and `loop/routing_hook.py` track `turn_outcome`, incrementing `consecutive_failures` only on `failed=True` main agent turns, resetting on successful turns / `/clear` / manual `/model` switches, leaving attachment holds untouched, and passing a read-only snapshot into `/btw` without mutating `st` (`D-03`). | ✓ VERIFIED | `loop/core.py:160-216,258,688,1126,1155-1175,1293,1356,1387`; `loop/routing_hook.py:123-194,383-447,719-789`; `tests/loop/test_loop_routing.py:2681-2885`; `tests/loop/test_btw.py:2789-2832`. |
| 6 | `routing/transports.py` enforces `allow_unlisted_choices` per question (`q_id == 'pick_effort'` allows unlisted effort labels while `'pick_model'` always enforces strict candidate-id membership, even in 1-RTT `{pick_model, pick_effort}` requests; direct `dm.ask(..., allow_unlisted_choices=True)` remains backward compatible; strings fail closed) (`D-04`). | ✓ VERIFIED | `routing/transports.py:614-673,727-745,964-975`; `tests/routing/test_routing_transports.py:1462-1548`. |
| 7 | `routing/transports.py:decision_result_to_engine_result()` tracks `Uncertain` per question (emitting `{'type': 'uncertain', 'reason': sanitized_reason}`) instead of collapsing `answers` to `None` when `pick_model` succeeded and only `pick_effort` returned `Uncertain` (`D-05`). | ✓ VERIFIED | `routing/transports.py:809-947`; `tests/routing/test_routing_transports.py:1549-1642`. |
| 8 | When `pick_model` returns `Uncertain` OR every question in `raw_questions` returns `Uncertain`, `decision_result_to_engine_result()` preserves `EngineResult(answers=None, uncertain=True, error=sanitized_reason, ...)` (`D-05`). | ✓ VERIFIED | `routing/transports.py:855-872,920-929`; `tests/routing/test_routing_transports.py:1591-1619`. |
| 9 | Multi-candidate routing in `routing/core.py:decide()` sends `{pick_model, pick_effort}` in a single 1-RTT request across all 5 `DecisionModel` engines (`native`, `openrouter`, `local`, `decisions_api`, `llm`), using the ordered canonical union (`<= 8` choices), and omits `pick_effort` when every survivor has `<= 1` level (`D-04`). | ✓ VERIFIED | `routing/questions.py:105-144`; `routing/core.py:1221-1235`; `tests/routing/test_routing.py:4055-4352`; `tests/loop/test_loop_routing.py`. |
| 10 | Calibrated probability engines (`native`, `openrouter`, `local`, `decisions_api`) project and renormalize the 1-RTT `pick_effort` distribution onto `C.levels` and select the highest-probability valid level; choice-only `llm` keeps `choice` if in `C.levels` else snaps to nearest-rank canonical level (`D-04`). | ✓ VERIFIED | `routing/questions.py:146-178`; `routing/core.py:814-841`; `tests/routing/test_routing.py:4091-4252`. |
| 11 | A 2nd scoped `pick_effort` call runs ONLY when `C` has custom/non-canonical levels outside the canonical union, or 1-RTT `pick_effort` is missing, invalid/zero-overlap, or `Uncertain` (`D-04`, `D-05`). | ✓ VERIFIED | `routing/core.py:791-888`; `tests/routing/test_routing.py` (`TestPhase29Unified1RttRouting` & Call-2 fallback tests). |
| 12 | When `pick_model` yields a valid model on `llm` and 1-RTT `pick_effort` is `Uncertain`, scoped Call 2 `pick_effort` runs; if Call 2 is also `Uncertain`, routing applies `_safe_default_effort()` (`'medium'` if in `C.levels`, else middle/first valid level passing `validate_routed_effort()`) rather than holding (`D-05`). | ✓ VERIFIED | `routing/core.py:796-812,866-875`; `tests/routing/test_routing.py:4253-4325`; `tests/routing/test_routing_strategy.py` (`test_nyquist_llm_effort_uncertain_stale_choice_and_effort_faults`). |
| 13 | `docs/ROUTING.md` and `README.md` reflect Phase 29 behavior (`ROUTE-08..10`), `.planning/todos/pending/2026-11-29-vsr-inspired-routing-and-effort-enhancements.md` is archived to `.planning/todos/done/`, and all full-repo CI gates + `D-24` pass. | ✓ VERIFIED | `docs/ROUTING.md:13-92,176-188,250-254`; `README.md:109-111`; `.planning/todos/done/2026-11-29-vsr-inspired-routing-and-effort-enhancements.md` present & `.planning/todos/pending/` empty; all 8 CI gates exit `0`. |

**Score:** 13/13 truths verified (0 behavior-unverified)

### Required Artifacts

| Artifact | Expected | Status | Details |
|---|---|---|---|
| `strands_code_cli/routing/strategy.py` | `DEFAULT_SWITCH_MARGIN = 0.0`, `"switch_margin"` in `_TOP_LEVEL_KEYS`, `RoutingStrategy.switch_margin`, `_parse_strategy()` parsing | ✓ VERIFIED | Lines `49-63,120-132,371-385`. Wired into `validate.py` and `core.py`. |
| `strands_code_cli/routing/validate.py` | `switch_margin` `0.0..1.0` validation in `_validate_knobs()` | ✓ VERIFIED | Lines `391-413`. Rejects bools, non-numbers, NaN, and out-of-range values; notes `(default)` when omitted. |
| `strands_code_cli/routing/questions.py` | `WARM_CACHE_*`, `is_warm_prefix_cache()`, `route_cost_delta()`, `format_routed_line()`, `build_decision_state()`, `CANONICAL_EFFORT_*`, `ordered_union_effort_levels()`, `build_unified_effort_question()`, `project_effort_probabilities()`, `snap_effort_choice()` | ✓ VERIFIED | Lines `21-68,105-178,199-286`. Wired across `routing/core.py` and `loop/routing_hook.py`. |
| `strands_code_cli/routing/core.py` | SAAR `gate_model()`, `RoutingTurnSignals` warm/escalation fields, 1-RTT `{pick_model, pick_effort}` `decide()`, `_resolve_effort()`, `_safe_default_effort()` | ✓ VERIFIED | Lines `224-416,697-714,791-1013,1124-1236`. `CC <= 10` across all functions. |
| `strands_code_cli/routing/transports.py` | Per-question `allow_unlisted_choices` & per-question `Uncertain` conversion in `decision_result_to_engine_result()` | ✓ VERIFIED | Lines `614-673,727-745,809-947,964-975`. Used by all 5 `DecisionModel` transports. |
| `strands_code_cli/loop/routing_hook.py` | `_signal_turn_outcome()`, `_note_cost_context()`, `turn_outcome` forwarding in `_route_pre_turn()` & `_route_side_spawn()` | ✓ VERIFIED | Lines `123-194,374-447,674-789`. Restricted-module hygiene intact. |
| `strands_code_cli/loop/core.py` | `st["turn_outcome"]` lifecycle across `_boot_loop_session()`, `_btw_context_for()`, `_handle_reply_action()`, `_handle_model_switch_action()`, `_run_routed_attachment_turn()`, `run_loop()` | ✓ VERIFIED | Lines `160-216,258,688,1126,1155-1175,1293,1356,1387,1485,1499,1587`. |
| `docs/ROUTING.md` & `README.md` | Documented 1-RTT routing, SAAR prefix-cache economics, `switch_margin`, `prev_*` escalation metadata, and `llm` `Uncertain` fallback | ✓ VERIFIED | `docs/ROUTING.md:13-92,176-188,250-254`; `README.md:109-111`. |
| `.planning/todos/done/2026-11-29-vsr-inspired-routing-and-effort-enhancements.md` | Archived completed vSR routing & effort todo | ✓ VERIFIED | Present in `todos/done/`; removed from `todos/pending/`. |

### Key Link Verification

| From | To | Via | Status | Details |
|---|---|---|---|---|
| `routing/core.py` | `cost/cost_context.py` | `cost_for(..., cache_read_tokens=..., cache_write_tokens=...)` (backed by `cache_prices_for()`) in `_effective_candidate_cost()` | ✓ WIRED | `routing/core.py:12,241-254`; `cost/cost_context.py:354-402`. |
| `routing/questions.py` | `cost/cost_context.py` | `cost_for(..., cache_read_tokens=..., cache_write_tokens=...)` in `_turn_cost_estimate()` / `route_cost_delta()` | ✓ WIRED | `routing/questions.py:10,199-254`. |
| `loop/core.py` | `loop/routing_hook.py` | `_snapshot_turn_outcome()` forwarded into `_route_pre_turn()` and `_route_side_spawn()` | ✓ WIRED | `loop/core.py:258,1126`. |
| `routing/core.py` | `routing/questions.py` | `ordered_union_effort_levels()`, `build_unified_effort_question()`, `project_effort_probabilities()`, `snap_effort_choice()` | ✓ WIRED | `routing/core.py:28-35,821,840,1226-1230`. |
| `routing/transports.py` | `routing/core.py` | `_ask_custom_system_one_sync()` `frozenset({"pick_effort"})` & `decision_result_to_engine_result()` per-question `{"type": "uncertain"}` consumed by `_try_1rtt_effort()` | ✓ WIRED | `routing/transports.py:830-873,964-975`; `routing/core.py:831-834`. |

### Behavioral Spot-Checks & Full Gate Execution (Live on `HEAD` `bd6776b`)

| Check | Command | Result | Status |
|---|---|---|---|
| Full test suite (`tests/`) | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q` | `2392 passed, 20 deselected, 1129 warnings in 68.26s` (exit `0`) | ✓ PASS |
| Rig & restricted-module hygiene (`tests/rig/`, `tests/cost/test_cost_context.py`) | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/rig/ tests/cost/test_cost_context.py -q` | `154 passed, 2 warnings in 10.90s` (exit `0`) | ✓ PASS |
| Ruff lint & format check | `uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts` | `All checks passed!`; `186 files already formatted` (exit `0`) | ✓ PASS |
| Cyclomatic complexity (`CC <= 10`) | `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts` | Exited `0` | ✓ PASS |
| Architecture contracts (7-layer DAG) | `uv run --group dev lint-imports` | `Analyzed 77 files, 312 dependencies. Contracts: 5 kept, 0 broken.` (exit `0`) | ✓ PASS |
| Lockfile & upstream `D-24` boundary | `uv lock --check && test -z "$(git diff ee42ea2 -- strands_code_agent/)"` | `Resolved 143 packages in 2ms`; empty diff (exit `0`) | ✓ PASS |
| Live Python spot-checks (`is_warm_prefix_cache`, `build_decision_state`, `ordered_union_effort_levels`, `project_effort_probabilities`, `snap_effort_choice`, `route_cost_delta`, `gate_model`, `decision_result_to_engine_result`, `_safe_default_effort`) | `uv run python -c ...` on `HEAD` (`bd6776b`) | Verified `is_warm_prefix_cache` (`300s`/`4096` boundaries), `build_decision_state` Turn-1 omission, `ordered_union_effort_levels` canonical order + `auto`, `project_effort_probabilities` (`0.75` renormalization), `snap_effort_choice` (`"medium"` -> `"low"`), warm `route_cost_delta` (`+0.2190` switch vs `+0.0000` stay), `gate_model` warm `switch_margin` hold vs cold switch, `decision_result_to_engine_result` per-question `Uncertain`, and `_safe_default_effort` (`"low"` on `["low", "high"]`). Also verified `strands.decisions._ask_system_one` natively submits multi-question `questions` dicts for `TypeSafeDecisionModel` and `DecisionsAPIDecisionModel`. | ✓ PASS |

### Requirements & Locked Decisions Coverage

| Item | Description | Status | Evidence |
|---|---|---|---|
| `ROUTE-08` (`D-01`, `D-02`) | SAAR prefix-cache-aware economics (`<= 300s` & `>= 4096` tokens), cache-sticky `gate_model()` via `cache_prices_for()`/`cost_for()`, history-aware `route_cost_delta()`, optional `switch_margin` (`0.0..1.0`, default `0.0`), restricted-module hygiene | ✓ SATISFIED | `routing/strategy.py`, `routing/validate.py`, `routing/questions.py`, `routing/core.py`, `loop/routing_hook.py`, `tests/cost/test_cost_context.py`. |
| `ROUTE-09` (`D-03`) | Privacy-safe `prev_model`, `prev_effort`, `prev_turn_failed`, `consecutive_failures` in `build_decision_state()` omitted on Turn 1, read-only on `/btw`, incremented on failed main turns, reset on success / `/clear` / `/model`, zero transcript/tool/file leaks | ✓ SATISFIED | `routing/questions.py:45-68`, `routing/core.py:697-714`, `loop/routing_hook.py:123-194`, `loop/core.py:160-216,258,688,1126,1155-1175,1293`. |
| `ROUTE-10` (`D-04`, `D-05`) | 1-RTT `{pick_model, pick_effort}` ordered-union routing across all 5 `DecisionModel` engines, probability projection & nearest-rank snapping, scoped Call-2 fallback, per-question `allow_unlisted_choices` & `Uncertain` preservation in `transports.py`, `llm` safe candidate default fallback, synced `docs/ROUTING.md` + `README.md`, archived todo | ✓ SATISFIED | `routing/transports.py`, `routing/questions.py:105-178`, `routing/core.py:791-888,1221-1235`, `docs/ROUTING.md`, `README.md`, `.planning/todos/done/2026-11-29-vsr-inspired-routing-and-effort-enhancements.md`. |

### Anti-Patterns Found

None. Debt-marker scan (`TBD|FIXME|XXX|TODO|HACK|PLACEHOLDER`) across `strands_code_cli/routing/`, `strands_code_cli/loop/core.py`, and `strands_code_cli/loop/routing_hook.py` returned zero matches. Restricted-module hygiene (`tests/cost/test_cost_context.py`), `ruff check`, `ruff format --check`, `xenon --max-absolute B`, `lint-imports` (`5/5`), `uv lock --check`, and `D-24` (`git diff ee42ea2 -- strands_code_agent/` empty) all passed cleanly.

### Human Verification Required

None — all Phase 29 requirements (`ROUTE-08`, `ROUTE-09`, `ROUTE-10`), locked decisions (`D-01`..`D-05`), and static/runtime gates are deterministically verified by automated tests and live checks on `HEAD`.

### Gaps Summary

No gaps found. All Phase 29 deliverables, contracts, documentation updates, todo archival, and CI gates are verified on `HEAD` (`bd6776b`).

---

_Verified: 2026-12-02T06:20:00Z_
_Verifier: the agent (gsd-verifier)_
