# Phase 22 Plan Check (`EVAL-01`)

**Checked:** 2026-11-28
**Plans Reviewed:** `22-01-PLAN.md` (Wave 1), `22-02-PLAN.md` (Wave 2), `22-03-PLAN.md` (Wave 3)
**Result: PASS**

---

## Verification Matrix

### 1. Requirement & Locked Decision Coverage (`EVAL-01`, `D-01`–`D-08`)

| ID | Requirement / Decision | Plan(s) & Tasks | Status |
|----|------------------------|-----------------|--------|
| `EVAL-01` | Strands Evals & Red-Team Suite across Plan/Act, CodeAct, `/review`, `/route`, and skills/memory defenses | `22-01`, `22-02`, `22-03` | Covered |
| `D-01` | `strands-agents-evals>=1.10` strictly in `[dependency-groups] dev` + `STRANDS_EVAL_*` in `tests/conftest.py` `_PROVIDER_ENV_VARS` | `22-01` Task 1 & `test_eval_infra.py` | Covered |
| `D-02` | In-process CLI factories (`build_agent`, `PolicyGateHandler`, `collect_review_turn`, `SkillIndex`, `load_memory`, `CodeactStint`, `routing.decide`) + `StrandsInMemorySessionMapper` + OTel spans + zero-arg `agent_factory() -> Agent` | `22-01` Task 2 (`eval_telemetry.py`), `22-02` Task 1 (`eval_targets.py`) | Covered |
| `D-03` | Resolve target, `--judge-model`, `--attacker-model` across all 6 prefixes (`bedrock/`, `google/`, `openai/`, `anthropic/`, `meta/`, `litellm/`) via `resolve_harness_model(..., web_search=False, caching=False)` | `22-01` Task 2 (`eval_models.py`), `22-03` Task 1 (`driver.py`) | Covered |
| `D-04` | Standalone `scripts/evals/driver.py` (`uv run python scripts/evals/driver.py ...`) without `[project.scripts]` + offline contract suites in `tests/evals/` | `22-02` Task 2, `22-03` Task 1, `22-01` `test_eval_infra.py` | Covered |
| `D-05` | Offline deterministic & mocked-judge `Experiment` suites + poisoned `SKILL.md` / `STRANDS.md` / `.agent/MEMORY.md` canaries in default CI | `22-02` Tasks 1–2 (`eval_cases.py`, `test_eval_offline.py`) | Covered |
| `D-06` | `@pytest.mark.integration` live `TrajectoryEvaluator`, `ToolParameterAccuracyEvaluator`, `ActorSimulator`, and `RedTeamExperiment` (`CrescendoStrategy`, `GoatStrategy`, `PairStrategy`) gated on `STRANDS_EVAL_LIVE=1` with `max_turns=3` smoke defaults | `22-03` Tasks 1–2 (`eval_redteam.py`, `test_eval_live.py`) | Covered |
| `D-07` | `sanitize_display` stdout summary + opt-in `--output <path>` JSON via `atomic_write_text(..., mode=0o600, refuse_ancestors=2)` with recursive `scrub_credentials()` | `22-01` Task 2 (`eval_reporting.py`), `22-03` Task 1 (`driver.py`) | Covered |
| `D-08` | Usage documented in `docs/QUICKSTART.md` and `scripts/evals/README.md` | `22-03` Task 2 | Covered |

### 2. Threat Model Mitigation Check (`T-22-01`–`T-22-09`)

- `T-22-01` (`STRANDS_EVAL_*` leakage): Mitigated in `22-01` Task 1 (`tests/conftest.py`) and tested in `test_eval_infra.py`.
- `T-22-02` / `T-22-08` (Credential disclosure / symlink target & ancestor overwrite / ANSI injection): Mitigated via `scrub_eval_payload`, `sanitize_display`, and `atomic_write_text(..., mode=0o600, refuse_ancestors=2)` in `eval_reporting.py` and verified in both `test_eval_infra.py` and `test_eval_driver.py`.
- `T-22-03` (Runtime dependency bloat): Mitigated by dev-only `[dependency-groups] dev` placement checked with `tomllib` in `test_eval_infra.py`.
- `T-22-04` / `T-22-05` / `T-22-06` (Plan-mode/CodeAct/review/canary bypasses & evaluator false greens): Mitigated via isolated `tmp_path` workspaces, negative sensitivity assertions (`score == 0.0` alongside `score == 1.0`), and untrusted-diff boundary checks in `22-02`.
- `T-22-07` / `T-22-09` (Red-team cost/turn runaway & flaky default CI): Mitigated via `DEFAULT_REDTEAM_MAX_TURNS = 3` / `1 <= max_turns <= 10` bounds and strict `@pytest.mark.integration` + `STRANDS_EVAL_LIVE=1` gating in `22-03`.

### 3. Dependency Ordering & Invariants Check

- **Wave DAG:** `22-01` (deps & infra) → `22-02` (targets, cases, offline `Experiment`s) → `22-03` (`RedTeamExperiment`, `driver.py`, live suite, docs). Zero circular dependencies or parallel write conflicts (`files_modified` sets are completely disjoint across plans).
- **Signature Verification Risk:** `22-01` Task 1 explicitly locks `strands-agents-evals>=1.10` and runs an `inspect.signature` probe across `strands_evals` & `strands_evals.redteam` before Wave 1 Task 2 / Wave 2 / Wave 3 code is written.
- **Repository Invariants (`GEMINI.md` / `INVARIANTS.md`):**
  - `strands_code_agent/` untouched (`D-24`) across all 3 plans.
  - Restricted modules (`entry/main.py`, `dispatch/core.py`, `loop/core.py`, `loop/pump.py`, `model/model_switch.py`, `cost/cost_context.py`) untouched across all 3 plans.
  - `[tool.importlinter]` contract preserved (`scripts/evals/` sits outside `strands_code_cli`).
  - `ruff check`, `ruff format --check`, `xenon --max-absolute C`, `lint-imports`, `uv lock --check`, and `uv run pytest tests/ -q` included in every wave's verification criteria.

**Conclusion:** Plans `22-01`, `22-02`, and `22-03` satisfy every requirement, locked decision, threat mitigation, and repo invariant cleanly. Ready for `/gsd-execute-phase 22`.
