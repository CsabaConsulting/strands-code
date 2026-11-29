# Phase 23: v2.0 Structural Review + Hygiene — Discussion Log

**Date:** 2026-11-28
**Baseline Commit:** `d7c68c9`

## Live Structural Baseline Verified Before Questions

Because `.planning/research/V1_V2_PARITY_AUDIT.md` predated Phases 19.1–22, live AST, `wc -l`, `radon cc`, and `grep` checks were run on `d7c68c9`:
- **Package 2-cycles:** `8` (`cost <-> model`, `dispatch <-> entry`, `entry <-> loop`, `entry <-> model`, `entry <-> sandbox`, `loop <-> policy`, `loop <-> ui`, `policy <-> ui`)
- **Module 2-cycles:** `2` (`loop.core <-> loop.pump`, `entry.subagent <-> loop.btw`)
- **Additional post-audit cross-layer edges:** `ui/attachments.py -> model/policy`, `policy/codeact.py -> sandbox/monty.py`
- **Monoliths > 1,500 LOC (`6` files, `14,472 / 28,469` CLI LOC):** `loop/core.py` (3,188), `dispatch/core.py` (2,911), `routing/core.py` (2,297), `memory/marketplace.py` (2,243), `model/model_switch.py` (2,057), `sandbox/box.py` (1,776)
- **Live complexity (`radon cc -s -n C`):**
  - `CC 20`: `3` (`_check_explicit_provider`, `price_table`, `_render_agent_env`) — note `_setup_decision_entries` (`B 8`) & `save_strategy` (`A 3`) were already lowered in Phase 19.1, while `_render_agent_env` (`box.py:820`) reached `20`.
  - `CC 18–19`: `7` (`_validate_rule` 19, `run_loop` 18, `_route_side_spawn` 18, `_setup_pick_candidates_typed` 18, `_candidate_skip_reason` 18, `resolve_harness_model` 18, `model_for_config` 18)
  - Total functions `CC > 10`: **`268`** (`127` in `strands_code_cli/`, `131` in `tests/`, `10` in `scripts/`)
- **Dead shims & dual compaction:** Confirmed `Bedrock_SETUP_POINTER` (`entry/main.py:78`), `_LEGACY_TRACE_LABELS` (`model/model_switch.py:258`), `routing/core.py:62-73` transport aliases, broken `agent.model.generate` (`cost_context.py:934`), and dual `create_harness(context_manager="auto")` + `maybe_auto_compact()` (`loop/core.py:444`).

## Questions & Locked Decisions

1. **Post-audit cycle resolution (`ui/attachments.py`, `sandbox/monty.py`, `entry/subagent.py`):**
   - **Selected:** Move `ui/attachments.py` → `dispatch/attachments.py`, `sandbox/monty.py` → `policy/monty.py` (with thin downward re-export in `sandbox/monty.py`), and `entry/subagent.py` → `loop/subagent.py`, enforcing all **5 `import-linter` contracts** cleanly (`D-01`).
2. **Backward compatibility on the 6 monolith breakups:**
   - **Selected:** Hard-migrate all production and test imports directly to canonical submodules with zero re-export facades (`D-02`).
3. **Cyclomatic complexity scope & CI gate:**
   - **Selected:** Refactor all `CC > 10` functions (`268` across `strands_code_cli/`, `tests/`, `scripts/`) to `<= 10` and tighten CI gate to `xenon --max-absolute B` (`D-03`).
4. **Compaction & broken `agent.model.generate` probe reconciliation:**
   - **Selected:** Retire broken `agent.model.generate` (direct `extractive_summarize` for `/compact`) and delegate automatic compaction to Strands harness `ContextManager`, retiring `maybe_auto_compact()` while preserving `/compact` and `/context` reporting (`D-04`).
5. **Follow-up — Systematic DRY duplication sweep (`D-09`):**
   - **Live AST/symbol scan surfaced:** `11` diverging control/character validation helpers (`box.py` ×2, `monty.py`, `policy/core.py`, `marketplace.py`, `provider_config.py`, `model_switch.py`, `transports.py`, `review.py`, `attachments.py`, `completer.py`, `scripts/evals/eval_models.py`) missing `Cf`/surrogate checks inconsistently; identical `_prompt_inline` clone (`dispatch/core.py`, `loop/core.py`); redundant `_atomic_write_text`/`_refuse_symlink` wrappers (`marketplace.py`, `box.py`); duplicate `_reject_json_constant`, `_confidence_cell`, `_nonempty`/`_TRUTHY`, `_REGION_RE`, `_SESSION_ID_RE`, `_ROUTE_PREFIXES`, `_CONFIG_DIR_NAME`, and `4` `_provider_of` helpers.
   - **Selected (`yes`):** Add dedicated `D-09` DRY audit & consolidation step onto canonical Layer-7/`model/`/`ui/`/`cost/`/`session/` leaves before finalizing Phase 23 splits.
