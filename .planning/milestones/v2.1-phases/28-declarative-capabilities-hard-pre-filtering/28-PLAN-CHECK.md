# Phase 28 Plan Check — PASSED

**Phase:** 28-declarative-capabilities-hard-pre-filtering (`ROUTE-06`, `ROUTE-07`)
**Checked against `HEAD`:** `147de38`
**Plans verified:** `28-01-PLAN.md`, `28-02-PLAN.md`, `28-03-PLAN.md`, `28-VALIDATION.md`
**Status:** All checks passed (0 blockers, 0 warnings, 0 advisories)

---

## Coverage Summary

| Requirement | Decision Ref | Plans | Status |
|---|---|---|---|
| `ROUTE-06` | `D-01` | `28-01`, `28-03` | Covered |
| `ROUTE-07` | `D-02`, `D-03`, `D-04`, `D-05` | `28-02`, `28-03` | Covered |

## Plan Summary

| Plan | Tasks | Files | Wave | Depends On | Status |
|---|---|---|---|---|---|
| `28-01` | 2 | 8 | 1 | `[]` | Valid |
| `28-02` | 2 | 2 | 1 | `[]` | Valid |
| `28-03` | 2 | 10 | 2 | `["28-01", "28-02"]` | Valid |

---

## Invariant & Codebase Verification

1. **Wave 1 file disjointness (`28-01` vs `28-02`):** 100% disjoint (`model/*`, `cost/cost_context.py`, `tests/model/*`, `tests/cost/test_cost_context.py` vs `dispatch/attachments.py`, `tests/ui/test_attachments.py`).
2. **7-Layer DAG & `import-linter` (`5/5`):**
   - `model/model_capabilities.py` (Layer 6 leaf-only: stdlib + `platformdirs` + `yaml` + `platform_io`).
   - `dispatch/attachments.py` (Layer 3 -> Layer 6 `model.model_switch`).
   - `routing/core.py` (Layer 5 -> Layer 6 `model.model_switch` & Layer 7 `cost.cost_context`).
   - `loop/routing_hook.py` (Layer 2 -> Layer 3 `dispatch.attachments` & Layer 7 `cost.cost_context`; `loop.pump` never imports `loop.core` or `routing_hook`).
   - `loop/btw.py` (Layer 2 -> Layer 6 `model.model_switch`).
3. **Complexity (`xenon --max-absolute B`, `CC <= 10`):**
   - Verified baseline `radon cc` on `HEAD` `147de38` and planned decompositions: `_openai_prefix_lookup()` / `openai_effort_spec()` (`CC <= 7`), `_stat_regular_within_bounds()` (`CC <= 6`), `_classify_inspected_target()` (`CC <= 4`), `inspect_turn_attachments()` (`CC <= 9`), `_candidate_exclusion_reason()` (`CC <= 8`), `filter_viable_candidates()` (`CC <= 6`), `decide()` (`CC <= 7`), `_route_pre_turn()` (`9`), `_route_side_spawn()` (`9`), `prepare_turn_prompt()` (`10 -> 9`).
4. **Restricted-module hygiene (`tests/cost/test_cost_context.py:1058-1140`):**
   - Zero `os.environ`/`os.getenv` tokens and zero unnegated `"budget"`, `"enforce"`, `"quota"`, or `"halt"` substrings across all restricted `model/`, `cost/`, `dispatch/`, and `loop/` modules.
5. **Backward compatibility & exact `file:line` references:**
   - All existing `supports_media()`, `convert_media_block()`, `fork_btw_history()`, `_route_pre_turn()`, `_route_side_spawn()`, `decide()`, `default_levels_for_model()`, `MODEL_LIMITS`, and `tests/policy/test_codeact.py:1272` contracts remain intact.
   - All unused imports (`_has_dash_prefix` in `resolve.py`, `openai_supported_efforts` in `routing/core.py`, `supports_media` in `attachments.py`/`btw.py`) and `gpt-6.1-sol` / `_convert_fork_block()` wiring are explicitly handled.
   - All attachment test references point to existing `tests/ui/test_attachments.py` with `Path.home` isolation.
6. **Nyquist verification sync:**
   - All 6 `<automated>` task verify commands across `28-01-PLAN.md`, `28-02-PLAN.md`, and `28-03-PLAN.md` match `28-VALIDATION.md` (`L42-47`) character-for-character.
