---
phase: 29-smart-routing-economics-escalation-1-rtt-decisions
plan: "02"
subsystem: routing
tags: [routing, transports, 1-rtt, allow-unlisted-choices, uncertain, system-one, llm-decision]
requires: []
provides:
  - "Per-question `allow_unlisted_choices` scoping (`_question_allows_unlisted()`, `_parse_system_one_payload()`, `_SystemOneCustomDecisionModel._ask()`, `_ask_custom_system_one_sync()`) in `strands_code_cli/routing/transports.py` (`D-04`, `ROUTE-10`)"
  - "Per-question `Uncertain` preservation (`_uncertain_engine_result()`, `_convert_or_uncertain_answer()`, `_collect_engine_answers()`, `decision_result_to_engine_result()`) in `strands_code_cli/routing/transports.py` (`D-05`, `ROUTE-10`)"
  - "Unit tests (`TestPhase29PerQuestionUnlistedAndUncertain`) in `tests/routing/test_routing_transports.py`"
affects:
  - strands_code_cli/routing/transports.py
  - tests/routing/test_routing_transports.py
tech-stack:
  added: []
  patterns:
    - "Per-question `allow_unlisted_choices: bool | Collection[str]` (`frozenset({'pick_effort'})` in `_ask_custom_system_one_sync`, with `str`/`bytes` and non-collection inputs failing closed to `False`) so `pick_model` enforces strict candidate-id membership on 1-RTT `{pick_model, pick_effort}` requests"
    - "Lossless per-question `Uncertain` conversion (`{'type': 'uncertain', 'reason': sanitized_reason}`) when `pick_model` commits and only non-`pick_model` questions are `Uncertain`, while holding (`answers=None, uncertain=True`) if `pick_model` or all questions are `Uncertain`"
key-files:
  created:
    - .planning/phases/29-smart-routing-economics-escalation-1-rtt-decisions/29-02-SUMMARY.md
  modified:
    - strands_code_cli/routing/transports.py
    - tests/routing/test_routing_transports.py
decisions:
  - "Extracted `_collect_engine_answers()`, `_convert_or_uncertain_answer()`, and `_uncertain_engine_result()` helpers so `decision_result_to_engine_result()` and `_collect_engine_answers()` both stay at `CC = 8` (`xenon --max-absolute B`)"
  - "Guarded `(str, bytes)` explicitly in `_question_allows_unlisted()` in addition to type-checking `(bool, set, frozenset, tuple, list)` in `_SystemOneCustomDecisionModel._ask()` so direct string inputs always fail closed"
requirements-completed:
  - ROUTE-10
status: complete
completed: "2026-12-02T05:52:35Z"
---

# Phase 29 Plan 02: Per-Question `allow_unlisted_choices` & Per-Question `Uncertain` in `routing/transports.py` (`ROUTE-10`) Summary

Implemented per-question `allow_unlisted_choices` scoping and lossless per-question `Uncertain` conversion in [strands_code_cli/routing/transports.py](../../../strands_code_cli/routing/transports.py) with targeted unit tests in [tests/routing/test_routing_transports.py](../../../tests/routing/test_routing_transports.py), keeping `CC <= 8` across new/updated symbols, `lint-imports` (`5/5`), `ruff`, and `D-24` green.

## Summary of Changes

- **Per-Question `allow_unlisted_choices` (`D-04`, `ROUTE-10`, `T-29-04`):**
  - Added `_question_allows_unlisted(allow_unlisted_choices, q_id)` (`CC = 3`) in [strands_code_cli/routing/transports.py](../../../strands_code_cli/routing/transports.py), preserving `bool` backward compatibility, failing closed (`False`) on `(str, bytes)`, and checking `q_id in allow_unlisted_choices` for collections.
  - Updated `_parse_system_one_payload()` (`CC = 7`) to accept `bool | Collection[str]` and evaluate `_question_allows_unlisted(allow_unlisted_choices, q_id)` per question before calling `_parse_custom_choice_answer()`.
  - Updated `_SystemOneCustomDecisionModel._ask()` (`CC = 4`) to normalize `kwargs.get("allow_unlisted_choices", False)` fail-closed (accepting only `bool | set | frozenset | tuple | list`, rejecting strings such as `"pick_model"` to `False`).
  - Updated `_ask_custom_system_one_sync()` (`CC = 5`) to pass `frozenset({"pick_effort"}) if "pick_effort" in questions else False` instead of `set(questions.keys()) == {"pick_effort"}`.
- **Per-Question `Uncertain` Handling (`D-05`, `ROUTE-10`, `T-29-05`):**
  - Added `_uncertain_engine_result()`, `_convert_or_uncertain_answer()`, and `_collect_engine_answers()` (`CC = 2`, `2`, `8`) and replaced `_first_uncertain_reason()` in `decision_result_to_engine_result()` (`CC = 8`).
  - When `"pick_model"` is present and `Uncertain`, or when every question in `raw_questions` is `Uncertain`, `decision_result_to_engine_result()` returns `EngineResult(answers=None, uncertain=True, error=sanitized_reason, ...)`.
  - When `"pick_model"` commits and only `"pick_effort"` (or a strict subset of non-`pick_model` questions) is `Uncertain`, `decision_result_to_engine_result()` preserves `{"type": "uncertain", "reason": _sanitize_uncertain_reason(val.reason)}` alongside the committed answer with `uncertain=False` and `error=None`.
- **Transport Unit Tests (`tests/routing/test_routing_transports.py`):**
  - Added `TestPhase29PerQuestionUnlistedAndUncertain` (`6` test methods, max `CC = 7`) covering:
    - Multi-question `{pick_model, pick_effort}` allowing unlisted `"max"` effort across `run_openrouter_decision` and `run_ollama_decision`.
    - Rejecting unlisted `pick_model` choices and probability keys (`error == "invalid table"`, `answers is None`).
    - Direct `dm.ask(..., allow_unlisted_choices="pick_model")` fail-closed `StructuredOutputException` and `allow_unlisted_choices={"pick_effort"}` scoping.
    - `decision_result_to_engine_result()` partial `Uncertain` preservation (both `llm_mode=True` and `llm_mode=False`, ANSI/control char sanitization) vs full/model `Uncertain` hold (`answers=None, uncertain=True`).
    - End-to-end `run_llm_decision()` with `_FakeLLMModel` preserving partial `Uncertain` on `pick_effort`.

## Deviations from Plan

- **Helper Extraction for `xenon` Rank B (`[Rule 2 - Static Gate Compliance]`):** Extracted `_collect_engine_answers()` (`CC = 8`) in addition to `_uncertain_engine_result()` (`CC = 2`) and `_convert_or_uncertain_answer()` (`CC = 2`) so `decision_result_to_engine_result()` stays at `CC = 8` (target `CC <= 8`).
- **Parallel Execution Constraint:** Per Wave 1 parallel-execution instructions, did not run `git add` / `git commit` or modify `STATE.md` / `ROADMAP.md`; parent orchestrator will run combined Wave 1 checks and commit `29-01` and `29-02` atomically.

## Verification

- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/routing/test_routing_transports.py -q` -> `35 passed in 1.86s`
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/routing/test_routing_transports.py tests/routing/test_routing.py tests/cost/test_cost_context.py -q` -> `346 passed, 6 deselected, 2 warnings in 10.46s`
- `uv run --group dev ruff check strands_code_cli/routing/transports.py tests/routing/test_routing_transports.py` -> `All checks passed!`
- `uv run --group dev ruff format --check strands_code_cli/routing/transports.py tests/routing/test_routing_transports.py` -> `2 files already formatted`
- `uv run --group dev xenon --max-absolute B strands_code_cli/routing/transports.py tests/routing/test_routing_transports.py` -> exited `0` (modified/added symbols max `CC = 8`)
- `uv run --group dev lint-imports` -> `Contracts: 5 kept, 0 broken.`
- `test -z "$(git diff ee42ea2 -- strands_code_agent/)"` -> exited `0` (`D-24` preserved)

## Self-Check: PASSED
