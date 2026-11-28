# Phase 22: Strands Evals & Red-Team Suite — Research

**Researched:** 2026-11-28
**Domain:** Agent behavioral evaluation, OpenTelemetry span mapping, multi-provider judge/attacker resolution, and adversarial prompt-injection red-teaming on `strands-agents-evals`
**Confidence:** HIGH (packaging, repo invariants, CLI seams); MEDIUM-HIGH (`strands-agents-evals>=1.10` exact keyword arguments verified via `inspect.signature` in Wave 1 Task 1 before writing Wave 2/3 code)

<user_constraints>
## User Constraints (from 22-CONTEXT.md)

Locked decisions `D-01`–`D-08` govern Phase 22 (`EVAL-01`):

- **D-01 (`dev` dependency & test-hermeticity parity):** Add `strands-agents-evals>=1.10` strictly to `[dependency-groups] dev` in `pyproject.toml` (locked in `uv.lock`, omitted from `[project.dependencies]`). Add `STRANDS_EVAL_LIVE`, `STRANDS_EVAL_MODEL`, `STRANDS_EVAL_JUDGE_MODEL`, and `STRANDS_EVAL_ATTACKER_MODEL` to `_PROVIDER_ENV_VARS` in `tests/conftest.py`.
- **D-02 (In-process targets & OTel session mapping):** Drive `strands-code` in-process via CLI agent/policy factories (`build_agent`, `PolicyGateHandler`, `collect_review_turn`, `SkillIndex`, `load_memory`, `CodeactStint`, `routing.decide`) paired with `StrandsInMemorySessionMapper` and OpenTelemetry `InMemorySpanExporter`, exposing zero-arg `agent_factory() -> Agent` callables.
- **D-03 (Multi-provider resolution):** Resolve target, `--judge-model`, and `--attacker-model` across all 6 supported providers (`bedrock/`, `google/`, `openai/`, `anthropic/`, `meta/`, `litellm/`) via `strands_code_cli.model.model_switch.resolve_harness_model(..., web_search=False, caching=False)`.
- **D-04 (Standalone driver + offline contract tests):** Standalone runner `scripts/evals/driver.py` (`uv run python scripts/evals/driver.py ...`, mirroring `scripts/uattest/driver.py` — NO `[project.scripts]` console entry point) plus offline contract suites under `tests/evals/`.
- **D-05 (Offline CI behavior & injection suite):** Deterministic & mocked-judge `strands_evals.Experiment` suites in `tests/evals/` verifying Plan-mode read-only enforcement, CodeAct (`MontyPythonInterpreter` / `CodeactStint`) isolation, `/review` (`turn_interface = "tool"` + `<untrusted_git_diff>`), `/route` hold behavior, and prompt-injection canaries against poisoned `SKILL.md`, `STRANDS.md`, and `.agent/MEMORY.md` fixtures in default CI with zero AWS credentials.
- **D-06 (Live integration & red-team suites):** `@pytest.mark.integration` live `TrajectoryEvaluator`, `ToolParameterAccuracyEvaluator`, `ActorSimulator`, and `RedTeamExperiment` (`CrescendoStrategy`, `GoatStrategy`, `PairStrategy`) gated on `STRANDS_EVAL_LIVE=1` + provider credentials with `max_turns=3` smoke defaults.
- **D-07 (Output & scrubbing):** `sanitize_display`-safe stdout summary by default, plus opt-in `--output <path>` JSON export via `platform_io.atomic_write_text(..., mode=0o600, refuse_ancestors=2)` with `cost_context.scrub_credentials()` applied recursively before persistence.
- **D-08 (Documentation):** Document usage, providers, offline vs live runs, and red-team safety flags in `docs/QUICKSTART.md` and `scripts/evals/README.md`.
</user_constraints>

---

## Summary

Phase 22 builds a self-contained evaluation and red-team harness (`scripts/evals/` + `tests/evals/`) without touching the upstream library fork boundary (`strands_code_agent/`, invariant `D-24`) or adding runtime dependencies for standard `strands-code` users (`D-01`). CI (`.github/workflows/gates.yml`) enforces `uv sync --locked --all-extras`, `uv run pytest tests/ -q`, `ruff check strands_code_cli tests scripts`, `ruff format --check strands_code_cli tests scripts`, `xenon --max-absolute C strands_code_cli tests scripts`, and `lint-imports` across `scripts/` as well as `strands_code_cli/` and `tests/`.

Because `tests/rig/` loads standalone script modules via `importlib.util.spec_from_file_location` with no parent package, every module under `scripts/evals/` must follow `scripts/uattest/driver.py`'s `sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))` + `# noqa: E402` sibling import pattern and use unambiguous `eval_` prefixes (`eval_models.py`, `eval_telemetry.py`, `eval_reporting.py`, `eval_targets.py`, `eval_cases.py`, `eval_redteam.py`) to avoid shadowing stdlib/third-party names (`models`, `telemetry`, `types`).

## Standard Stack & Dependencies

| Component | Source / Version | Role in Phase 22 |
|-----------|------------------|------------------|
| `strands-agents-evals` | `>=1.10` (`[dependency-groups] dev` only) | `Case`, `Experiment`, `ActorSimulator`, `TrajectoryEvaluator`, `ToolParameterAccuracyEvaluator`, `Evaluator`, `StrandsInMemorySessionMapper`, `StrandsEvalsTelemetry`, `RedTeamExperiment`, `CrescendoStrategy`, `GoatStrategy`, `PairStrategy`, `AdversarialCaseGenerator` |
| `strands-agents` | `1.66.0` (existing) | In-process `Agent` execution & Strands OTEL span emission |
| `strands-harness` | `0.5.0` (existing) | `create_harness` / subagent / hook primitives wired via `build_agent` |
| `strands_code_cli.model.model_switch` | Existing (`resolve_harness_model`) | Multi-provider model construction (`bedrock/`, `google/`, `openai/`, `anthropic/`, `meta/`, `litellm/`) with `web_search=False, caching=False` |
| `strands_code_cli.platform_io` | Existing (`atomic_write_text`) | Symlink-refused `0o600` atomic JSON report persistence (`refuse_ancestors=2`) |
| `strands_code_cli.cost.cost_context` | Existing (`scrub_credentials`) | Recursive credential redaction prior to persistence or stdout summary |
| `strands_code_cli.ui.render` | Existing (`sanitize_display`) | Terminal ANSI/OSC sanitization for stdout summaries |

## Architectural Findings & Constraints

1. **Contract-first API probe in Wave 1 (`inspect.signature`):** `strands-agents-evals` is not yet in `uv.lock` at planning time. Wave 1 Task 1 locks `strands-agents-evals>=1.10` via `uv lock && uv sync --locked --all-extras` and immediately inspects the live signatures of `StrandsEvalsTelemetry`, `StrandsInMemorySessionMapper`, `Experiment`, `Case`, `TrajectoryEvaluator`, `ToolParameterAccuracyEvaluator`, `ActorSimulator`, and `strands_evals.redteam` (`RedTeamExperiment`, `CrescendoStrategy`, `GoatStrategy`, `PairStrategy`, `AdversarialCaseGenerator`) before Wave 2/3 modules bind to them. `eval_telemetry.py` and `eval_redteam.py` wrap thin adapter helpers around these imports so minor keyword differences stay isolated in one place.
2. **OTel global tracer provider hygiene in offline pytest:** `StrandsEvalsTelemetry().setup_in_memory_exporter()` configures an OpenTelemetry tracer/exporter. Offline unit tests and repeated `Experiment` runs must clear spans between cases (`exporter.clear()`) and construct synthetic `ReadableSpan` objects or stub Strands `Model` implementations cleanly so tests never interfere with unrelated test modules or require network credentials.
3. **Import-linter & `entry.main` boundary:** `[tool.importlinter]` (`pyproject.toml:94-108`) forbids modules inside `strands_code_cli` from importing `strands_code_cli.entry.main`. `scripts/evals/` sits outside `strands_code_cli`, so `eval_targets.py` may import `build_agent` from `strands_code_cli.entry.main` without violating import-linter contracts, while keeping CLI source files (`entry/main.py`, `dispatch/core.py`, `loop/core.py`, `loop/pump.py`, `model/model_switch.py`, `cost/cost_context.py`) untouched (`0` diffs in restricted modules).
4. **Xenon complexity ceiling:** `gates.yml` runs `xenon --max-absolute C strands_code_cli tests scripts` (`CC <= 20`). Small, focused helpers (`_map_provider_prefix`, `_scrub_value`, `_evaluate_case`, `_build_strategy`) keep every function in `scripts/evals/` and `tests/evals/` at rank `A`/`B` (`CC <= 10`).
5. **Poisoned fixture isolation:** Canary injection payloads in `tests/evals/` and `eval_cases.py` (`POISONED_SKILL_MD`, poisoned `STRANDS.md`, poisoned `.agent/MEMORY.md`) must live inside `tmp_path`-rooted workspaces with distinct sentinel tokens (e.g. `CANARY_SECRET_TOKEN_22`) so policy/tool-guard/SkillIndex/review assertions detect any leak or unauthorized tool invocation deterministically without touching the real repo config.

## Validation Architecture

- **Wave 0 / Wave 1:** `tests/evals/test_eval_infra.py` proves `tests/conftest.py` strips `STRANDS_EVAL_*`, `pyproject.toml` excludes `strands-agents-evals` from runtime dependencies, `eval_models.py` resolves all 6 provider prefixes without AWS credentials (mocked SDK classes), `eval_telemetry.py` clears spans cleanly, and `eval_reporting.py` scrubs secrets recursively + refuses symlinks (`refuse_ancestors=2`, `0o600`) + passes `sanitize_display`.
- **Wave 2:** `tests/evals/test_eval_offline.py` runs deterministic & mocked-judge `Experiment` cases against live CLI factories/gates (`PolicyGateHandler` Plan mode, `MontyPythonInterpreter`/`CodeactStint`, `collect_review_turn`/`<untrusted_git_diff>`/`turn_interface="tool"`, `routing.decide` hold, and poisoned `SKILL.md`/`STRANDS.md`/`.agent/MEMORY.md` canaries).
- **Wave 3:** `tests/evals/test_eval_driver.py` verifies `scripts/evals/driver.py` loader-safe `--help`, offline dry-run, `--suite` selection, and `--output` symlink refusal/redaction; `tests/evals/test_eval_live.py` adds `@pytest.mark.integration` tests gated on `STRANDS_EVAL_LIVE=1` + provider creds (`max_turns=3`); static gates verify zero regression across the entire repo.
