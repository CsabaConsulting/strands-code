---
created: 2026-11-29T16:45:00-08:00
title: Fix same-model routed effort not applied to agent.model
area: routing
priority: high
source: gsd-explore (vSR comparison)
files:
  - strands_code_cli/loop/routing_hook.py
  - strands_code_cli/routing/core.py
  - strands_code_cli/loop/history.py
---

## Problem

When the router keeps the **same model** (`pick.model == current_model`) and selects a different thinking **effort** (e.g., `low` -> `high`, or *every* ask in a single-candidate strategy), the CLI records the routed effort event and prints `Routed -> <model> (<effort>)`, but never actually updates `agent.model`'s thinking budget:

1. **Main-turn hook (`strands_code_cli/loop/routing_hook.py:508-538`, `_route_pre_turn`):**
   - Lines 508-521 only call `_apply_routed_pick(...)` when `if pick.model != current_model:`.
   - When `pick.model == current_model`, `applied` remains `True`, so lines 522-537 still record `effort=pick.effort` in `routing_events` and print the `Routed` transcript line while `agent.model` keeps the previous turn's effort configuration.
2. **Side-channel hook (`strands_code_cli/loop/routing_hook.py:329-366`, `_apply_side_pick`):**
   - Lines 339-340 return early (`if pick.model == current_model: return True`) without rebuilding `kwargs["model"]` or setting `kwargs["effort"]` for `pick.effort`, so `/btw` side spawns on the same model also ignore routed effort changes.
3. **Validation bypass (`strands_code_cli/routing/core.py:541,579,713`):**
   - `_decide_single_candidate()` (`L541`, `L579`) and `_evaluate_model_answer()` (`L713`) skip `validate_routed_effort()` whenever `model_id == current_model`.
   - Once same-model effort updates actually apply to `agent.model`, validation must run whenever the effort changes (or unconditionally for picked effort) rather than only on cross-model switches.

## Solution

1. **Track active effort** on `agent` / loop state (or inspect current resolved effort on `agent.model`).
2. **Apply same-model effort updates cleanly:**
   - In `_route_pre_turn()`, when `pick.model == current_model` and `pick.effort != current_effort`, validate `pick.effort` and update `agent.model`'s effort (via an effort-only apply path or `apply_switch` without unnecessary history conversion/stashing).
   - In `_apply_side_pick()`, when `pick.model == current_model` and `pick.effort` differs from the active model's effort, validate `pick.effort` and resolve `kwargs["model"]` + `kwargs["effort"] = pick.effort`.
3. **Align validation in `routing/core.py`:** ensure `validate_routed_effort()` guards same-model effort changes as well as cross-model switches.

## Verification

- Unit tests in `tests/routing/` and `tests/loop/` covering:
  - Single-candidate strategy switching effort across consecutive turns (`low` -> `high` -> `off`).
  - Multi-candidate strategy keeping `current_model` while changing effort.
  - `/btw` side-channel spawn keeping `current_model` while routing a different effort.
  - Unsupported routed effort on `current_model` holding safely instead of crashing or silently mismatching.
