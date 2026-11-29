# Phase 23 Plan Check (`STRUCT-02`, `CLEANUP-02`)

**Checked:** 2026-11-28
**Plans Reviewed:** `23-01-PLAN.md` (Wave 1) through `23-06-PLAN.md` (Wave 6)
**Result: PASS**

---

## Verification Matrix

### 1. Requirement & Locked Decision Coverage (`STRUCT-02`, `CLEANUP-02`, `D-01`–`D-09`)

| ID | Requirement / Decision | Plan(s) & Tasks | Status |
|---|---|---|---|
| `STRUCT-02` | 7-layer DAG, 5 `import-linter` contracts, monolith breakups, `CC <= 10` | `23-01`–`23-05` | Covered |
| `CLEANUP-02` | Auto-compaction reconciliation, dead `v1.0` shim sweep, DRY consolidation, full docs resync | `23-01`–`23-06` | Covered |
| `D-01` | 6 Audit §3.B cycle moves + 3 post-audit moves (`ui/attachments.py` → `dispatch/`, `sandbox/monty.py` → `policy/` w/ downward shim, `entry/subagent.py` → `loop/`) + 5 `import-linter` contracts | `23-01` Tasks 1–2 | Covered |
| `D-02` | Zero re-export facades on all 6 >1,500-LOC monoliths (hard-migrated imports) | `23-02`, `23-03`, `23-04` | Covered |
| `D-03` | All `268` `CC > 10` functions (`127` CLI, `131` tests, `10` scripts) refactored to `CC <= 10`; `.github/workflows/gates.yml` tightened to `xenon --max-absolute B` | `23-02`–`23-05` | Covered |
| `D-04` | Retire broken `agent.model.generate` probe (`cost_context.py:934`) & `maybe_auto_compact()` (`loop/core.py:444`); explicit `context_manager="auto"` in `entry/main.py`; keep `/compact` & `/context` | `23-02` Task 1, `23-04` Task 2 | Covered |
| `D-05` | Retire `Bedrock_SETUP_POINTER`, dead `routing/core.py:62-73` transport aliases, `_LEGACY_TRACE_LABELS`, and duplicate constants | `23-02`–`23-04` | Covered |
| `D-06` | Update `README.md`, `AGENTS.md`, `GEMINI.md`, `.planning/INVARIANTS.md`, all 7 `.planning/codebase/*` docs, `PROJECT.md`, and `ROADMAP.md` | `23-06` Tasks 1–2 | Covered |
| `D-07` | `strands_code_agent/` untouched (`D-24`), restricted-module env/vocabulary hygiene, `uv lock --check`, `ruff`, `xenon B`, `lint-imports` (5/5), pytest/`rig`/`evals` green | `23-01`–`23-06` | Covered |
| `D-08` | Zero new `v2.1+` user-facing features | `23-01`–`23-06` | Covered |
| `D-09` | AST/symbol/regex DRY sweep: all `11` control-char filters → `platform_io.has_unsafe_chars`, `_prompt_inline` → `ui/`, `_atomic_write_text`/`_refuse_symlink` wrappers retired, `_reject_json_constant`/`_nonempty`/`_TRUTHY`/`APP_CONFIG_DIR_NAME`/`_REGION_RE` → `platform_io.py`, `_confidence_cell`/`_ROUTE_PREFIXES` → `cost/`, `_SESSION_ID_RE` → `session/`, `4` `_provider_of` → `model/` | `23-01`–`23-05` | Covered |

### 2. Dependency Ordering & Invariants Check

- **Wave DAG:** Strict linear wave progression `23-01` (DAG & leaves) → `23-02` (Layers 6–7 splits + `CC <= 10`) → `23-03` (Layers 4–5 splits + `CC <= 10`) → `23-04` (Layers 1–3 splits + `CC <= 10`) → `23-05` (`scripts/` + `tests/` `CC <= 10` + CI gate) → `23-06` (docs resync + full gate verification). Zero wave overlap or write conflicts; `lint-imports` stays green from Wave 1 completion onward.
- **T-14-02 CWD `.env` Guard:** Preserved in `23-01` by moving `disable_cwd_dotenv()` into `platform_io.py` and calling it directly in `strands_code_cli/__init__.py` prior to lazy `__getattr__("main")`.
- **Restricted-Module Hygiene (`test_no_budgets_or_enforcement_vocabulary` & `test_no_credential_persistence_sinks`):** Preserved and explicitly extended in `23-04` Task 2 to cover all extracted pure split submodules under `model/`, `cost/`, `dispatch/`, and `loop/`.
- **D-24 Invariant:** `strands_code_agent/` is outside `files_modified` across all 6 plans and checked with `git diff ee42ea2 -- strands_code_agent/`.

**Conclusion:** Plans `23-01` through `23-06` cover 100% of `STRUCT-02`, `CLEANUP-02`, and `D-01`–`D-09` with clean wave sequencing. Ready for `/gsd-execute-phase 23`.
