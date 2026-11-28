# Phase 23: v2.0 Structural Review + Hygiene — Context

**Gathered:** 2026-11-28
**Status:** Ready for planning (`STRUCT-02`, `CLEANUP-02`)

<domain>
## Phase Boundary

Untangle the post-v2.0 inter-package import cycles into an enforced **7-layer DAG** (`5 import-linter` contracts), split all 6 oversized (>1,500-LOC) monolith modules cleanly with hard-migrated imports, bring the entire repository (`strands_code_cli/`, `tests/`, `scripts/`) under `xenon --max-absolute B` (`CC <= 10`), reconcile auto-compaction with harness `ContextManager` while retiring the broken `agent.model.generate` probe, sweep dead `v1.0` shims, and resync repo documentation & `.planning/` maps against the shipped `v2.0` tree (`STRUCT-02`, `CLEANUP-02`).

Does **not** add new user-facing features (`SKILL-04`, `LOOP-05`, `TOOL-06`, `MODE-03`, `REVIEW-02` stay deferred to `v2.1+`) and keeps `strands_code_agent/` byte-identical to upstream `ee42ea2` (`D-24`).

</domain>

<decisions>
## Implementation Decisions

### DAG Architecture & Post-Audit Cycle Resolution (`STRUCT-02`)
- **D-01 (Strict 7-Layer DAG + 5 `import-linter` Contracts):** Execute all 6 original surgical moves from `.planning/research/V1_V2_PARITY_AUDIT.md` Part IV §3.B (`StdinGuard`/`stdin_guard` → `ui/`, `ProviderConfig` + `_validate_base_url` + unified `provider_of()` + credential predicates → `model/`, `override_count` parameter breaking `cost <-> model`, `is_in_strands_box()` → `platform_io.py`, cancel/broker helpers → `loop/pump.py`, lazy `strands_code_cli/__init__.py` via `__getattr__`) **plus** resolve all 3 post-audit cycles discovered on `d7c68c9`:
  1. Move `ui/attachments.py` → `dispatch/attachments.py` (`ui/completer.py` stays pure leaf in `ui/`).
  2. Move `sandbox/monty.py` → `policy/monty.py` with a thin downward re-export shim in `sandbox/monty.py` (breaks `policy -> sandbox` without breaking downward callers).
  3. Move `entry/subagent.py` → `loop/subagent.py` (breaks `entry.subagent <-> loop.btw` and makes `entry` a strict top-level composition root).
  4. Enforce **5 `import-linter` contracts** in `pyproject.toml`:
     - `layers`: `entry` → `loop` → `dispatch` → `sandbox` → `routing` → `{model, policy, memory}` → `{cost, session, ui, platform_io}`
     - `forbidden` (`entry` composition-root-only: zero non-entry imports of `strands_code_cli.entry.*`)
     - `independence` (pure leaves: `cost`, `session`, `ui`, `platform_io` never depend on one another or upper layers)
     - `forbidden` (no feature module `{dispatch, sandbox, routing, model, policy, memory}` → `loop`)
     - `forbidden` (no `loop.pump` → `loop.core`)

### Monolith Breakups & Import Strategy (`STRUCT-02`)
- **D-02 (Zero Re-Export Facades on the 6 Monoliths — Hard Migration):** Split all 6 oversized (>1,500 LOC) monoliths (`loop/core.py` 3,188 LOC, `dispatch/core.py` 2,911 LOC, `routing/core.py` 2,297 LOC, `memory/marketplace.py` 2,243 LOC, `model/model_switch.py` 2,057 LOC, `sandbox/box.py` 1,776 LOC) into focused, single-purpose submodules and hard-migrate **every production and test import** directly to canonical submodules with **zero** re-export facades on the 6 split monoliths (only `sandbox/monty.py` carries the intentional thin downward re-export per `D-01`).

### Repo-Wide Complexity Ceiling (`STRUCT-02`)
- **D-03 (Refactor All `CC > 10` Functions & Tighten CI Gate to `xenon --max-absolute B`):** Refactor every function exceeding `CC 10` across the entire CI surface (`radon cc -s -n C` live baseline on `d7c68c9`: `127` in `strands_code_cli/`, `131` in `tests/`, `10` in `scripts/` = `268` total, including all three `CC 20` functions `_check_explicit_provider`, `price_table`, `_render_agent_env` and all seven `CC 18–19` hotspots) to `CC <= 10` (rank `A`/`B`), and tighten `.github/workflows/gates.yml`, `.planning/INVARIANTS.md`, `AGENTS.md`, and `GEMINI.md` from `xenon --max-absolute C` to `xenon --max-absolute B strands_code_cli tests scripts`.

### Auto-Compaction, Dead `v1.0` Shims & Doc Sync (`CLEANUP-02`)
- **D-04 (Delegate Auto-Compaction to Harness `ContextManager` + Clean `/compact`):** Retire the broken `agent.model.generate` probe in `cost/cost_context.py:934` (`model_summarize` / `/compact` uses `extractive_summarize` directly without dead probing) and delegate automatic compaction to Strands harness `ContextManager` (`create_harness(context_manager="auto")`), retiring duplicate `maybe_auto_compact()` in `loop/core.py:444` (and updating its unit test) while keeping manual `/compact` and `/context` reporting intact.
- **D-05 (Dead `v1.0` Shim Sweep):** Remove `Bedrock_SETUP_POINTER` (`entry/main.py:78`), dead `routing/core.py` transport alias facades (`lines 62-73`), `_LEGACY_TRACE_LABELS` (`model/model_switch.py:258` + legacy trace tests), dead exports, and duplicated `_SUMMARY_MARKER` / `_ROUTE_PREFIXES` / `_has_unsafe*` helpers consolidated onto canonical leaves.
- **D-06 (Repository & `.planning/` Documentation Resync):** Update `README.md`, `AGENTS.md`, `GEMINI.md`, `.planning/INVARIANTS.md`, `.planning/codebase/*` (`ARCHITECTURE.md`, `STACK.md`, `STRUCTURE.md`, `CONVENTIONS.md`, `INTEGRATIONS.md`, `TESTING.md`, `CONCERNS.md`), `.planning/PROJECT.md`, and `.planning/ROADMAP.md` to accurately reflect the final shipped `v2.0` DAG, `5` import-linter contracts, `xenon --max-absolute B` gate, and Phase 13–23 capabilities.

### Systematic Cross-Module DRY Consolidation (`CLEANUP-02`)
- **D-09 (AST Duplication Sweep & Single-Source Leaf Consolidation):** Include a dedicated AST/symbol/regex DRY sweep across `strands_code_cli/` and `scripts/evals/` in Phase 23 planning & execution to eliminate cross-module clones and unify edge-case behavior onto Layer-7/`model/` leaves:
  1. **Unified character/control-safety predicate (`11` sites → `1`):** Consolidate all hand-rolled control-char checks (`box.py` ×2, `monty.py`, `policy/core.py`, `marketplace.py`, `provider_config.py`, `model_switch.py`, `transports.py`, `review.py`, `attachments.py`, `completer.py`, and `scripts/evals/eval_models.py`) onto a single parameterized Layer-7 helper in `platform_io.py` (`has_unsafe_chars(text, *, allow_whitespace=False, allow_newlines=False, forbid_chars="")`), uniformly enforcing `Cc`, `Cf` (Bidi/zero-width), and UTF-16 surrogate (`0xD800–0xDFFF`) protection across every caller.
  2. **AST/symbol clones consolidated onto canonical leaves:** Move `_prompt_inline` (`dispatch/core.py:749` & `loop/core.py:135`) into `ui/`; retire redundant `_atomic_write_text` / `_refuse_symlink` wrappers (`marketplace.py`, `box.py`) in favor of direct `platform_io` calls; unify `_reject_json_constant` (`marketplace.py`, `transports.py`), `_nonempty` / `_TRUTHY` (`first_run.py`, `box.py`), and `APP_CONFIG_DIR_NAME` (`provider_config.py`, `model_capabilities.py`, `policy/core.py`, `routing/core.py`, `box.py`) into `platform_io.py`; unify `_confidence_cell` & `_ROUTE_PREFIXES` into `cost/`; unify `_REGION_RE` into `platform_io.py` (or `cost/`); unify `_SESSION_ID_RE` into `session/`; and unify the `4` diverging `_provider_of` helpers (`first_run.py`, `provider_config.py`, `model_switch.py`, `box.py`) into `model/` (`D-01`).

### Non-Negotiable Invariants & Deferred Scope
- **D-07 (Repository Invariants Preserved):** `strands_code_agent/` remains completely unmodified (`git diff ee42ea2 -- strands_code_agent/` empty, `D-24`), zero `os.environ`/`os.getenv` tokens or unnegated `"budget"`/`"enforce"`/`"quota"`/`"halt"` substrings in restricted modules (and their extracted split submodules), `uv lock --check`, `ruff check`, `ruff format --check`, `xenon --max-absolute B`, `lint-imports` (5 contracts), full default pytest suite, `tests/rig/`, and `tests/evals/` all green.
- **D-08 (Deferred Scope):** No new runtime features (`SKILL-04`, `LOOP-05`, `TOOL-06`, `MODE-03`, `REVIEW-02` stay deferred to `v2.1+`); zero CLI command or behavioral regressions.

</decisions>

<canonical_refs>
## Canonical References

**Downstream agents MUST read these before planning or refactoring:**
- `.planning/research/V1_V2_PARITY_AUDIT.md` — Part IV §3.B & §3.C baseline structural audit
- `.planning/INVARIANTS.md` — Restricted modules, security & persistence checklists, static CI gates
- `.github/workflows/gates.yml` — CI gate definitions (`ruff`, `xenon`, `lint-imports`, `pytest`, `uv sync --locked`)
- `pyproject.toml` — Existing `[tool.importlinter]` contract (`lines 94-108`) & `[tool.ruff]` settings
- `strands_code_cli/platform_io.py` — Shared dependency-free leaf (`atomic_write_text`, `refuse_symlink`)

</canonical_refs>

<deferred>
## Deferred Ideas

- `v2.1+` backlog features (`SKILL-04`, `LOOP-05`, `TOOL-06`, `MODE-03`, `REVIEW-02`).
- Modifying upstream `strands_code_agent/` outside explicit upstream resyncs (`D-24`).

</deferred>

---

*Phase: 23-v2-0-structural-review-hygiene*
*Context gathered: 2026-11-28*
