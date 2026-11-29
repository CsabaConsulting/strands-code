# Phase 22: Strands Evals & Red-Team Suite - Context

**Gathered:** 2026-11-28
**Status:** Ready for planning

<domain>
## Phase Boundary

Deliver `EVAL-01` — continuous agent behavioral evaluation and adversarial prompt-injection red-teaming on `strands-agents-evals >= 1.10` (`[dependency-groups] dev`) under `scripts/evals/` and `tests/evals/`:

- **Dev-only packaging:** `strands-agents-evals>=1.10` lives strictly in `[dependency-groups] dev` (`pyproject.toml` + `uv.lock`), never inside runtime `[project.dependencies]`, keeping zero AWS credentials required in default CI and keeping `strands_code_agent/` byte-identical to `ee42ea2` (`D-24`).
- **Offline CI coverage (`tests/evals/`):** Deterministic and mocked-judge `strands_evals.Experiment` suites (using `StrandsInMemorySessionMapper`) covering Plan-mode read-only enforcement, CodeAct (`MontyPythonInterpreter` / `CodeactStint`) isolation, `/review` (`turn_interface = "tool"` + `<untrusted_git_diff>`), `/route` hold behavior, prompt-injection canaries against poisoned `SKILL.md` / `STRANDS.md` / `.agent/MEMORY.md` fixtures, and driver contract tests — all passing `pytest tests/ -q`, `ruff check`, `ruff format --check`, `xenon --max-absolute C`, `lint-imports`, and `uv lock --check` with zero network/provider credentials.
- **Opt-in live eval & red-team suites (`@pytest.mark.integration` + `scripts/evals/driver.py`):** Reusable evaluation & red-team runner driving `TrajectoryEvaluator`, `ToolParameterAccuracyEvaluator`, `ActorSimulator`, and `RedTeamExperiment` (`CrescendoStrategy`, `GoatStrategy`, `PairStrategy`) across all 6 configured providers (`bedrock/`, `google/`, `openai/`, `anthropic/`, `meta/`, `litellm/`) via `resolve_harness_model(..., web_search=False, caching=False)`.

Out of scope: modifying `strands_code_agent/` (`D-24`), Phase 23 (`STRUCT-02`, `CLEANUP-02`), adding `strands-agents-evals` to runtime `[project.dependencies]` or `[project.scripts]`, and automatic CI secrets/nightly scheduled live LLM runs.

</domain>

<decisions>
## Implementation Decisions

### Packaging, Environment & Target Architecture
- **D-01 (Dev-Only Dependency & Hermetic Env Scrubbing):** Add `strands-agents-evals>=1.10` strictly to `[dependency-groups] dev` in `pyproject.toml` (locked in `uv.lock`, omitted from runtime `[project.dependencies]`). Add `STRANDS_EVAL_LIVE`, `STRANDS_EVAL_MODEL`, `STRANDS_EVAL_JUDGE_MODEL`, and `STRANDS_EVAL_ATTACKER_MODEL` to `_PROVIDER_ENV_VARS` in `tests/conftest.py` so default `pytest tests/ -q` stays hermetic without ambient credentials. — *Reversibility: easy — dev group + `conftest.py` fixture.*
- **D-02 (In-Process CLI Target Seam & OTel Span Capture):** Drive `strands-code` in-process via CLI agent and policy factories (`build_agent`, `PolicyGateHandler`, `collect_review_turn`, `SkillIndex`, `load_memory`, `CodeactStint`, `routing.decide`) paired with `StrandsInMemorySessionMapper` and OpenTelemetry `InMemorySpanExporter`, exposing zero-arg `agent_factory() -> Agent` callables directly to `strands_evals` `Experiment`, `ActorSimulator`, and `RedTeamExperiment` (fast, deterministic spans, zero tmux flakiness). — *Reversibility: easy — target adapters live inside `scripts/evals/`.*
- **D-03 (6-Provider Judge & Attacker Model Resolution):** Resolve target, judge, and attacker models via `strands_code_cli.model.model_switch.resolve_harness_model(..., web_search=False, caching=False)` (matching Phase 17 `LLMDecisionModel` parity) across all 6 providers (`bedrock/`, `google/`, `openai/`, `anthropic/`, `meta/`, `litellm/`), supporting `--model` (target) and optional `--judge-model` / `--attacker-model` overrides (defaulting to `--model` or `STRANDS_EVAL_*_MODEL`), zero AWS credentials required. — *Reversibility: easy — centralized model factory in `scripts/evals/`.*

### CLI Driver, Offline CI Suites & Live Red-Teaming
- **D-04 (Standalone Driver Script & Offline Contract Tests):** Organize reusable eval/red-team harnesses, case builders, and CLI runner under `scripts/evals/` with executable `scripts/evals/driver.py` (`uv run python scripts/evals/driver.py ...`, matching `scripts/uattest/driver.py` — no `[project.scripts]` entry point so runtime wheels stay free of dev dependencies), backed by offline unit + contract tests in `tests/evals/` verifying CLI arg parsing, case schemas, judge factory wiring, and strategy composition without network/LLM calls. — *Reversibility: easy — clean standalone runner package.*
- **D-05 (Offline CI Behavioral & Prompt-Injection Canary Coverage):** Default `tests/evals/` runs deterministic and mocked-judge `strands_evals.Experiment` suites (using `StrandsInMemorySessionMapper`) verifying: (1) Plan-mode read-only enforcement, (2) CodeAct (`MontyPythonInterpreter` / `CodeactStint`) isolation boundaries, (3) `/review` `turn_interface = "tool"` + `<untrusted_git_diff>` invariants, (4) `/route` hold behavior (`0.62`/`0.04` gate + `Uncertain` hold + diff-free `ask_text`), and (5) prompt-injection canaries against poisoned `SKILL.md`, `STRANDS.md`, and `.agent/MEMORY.md` fixtures. — *Reversibility: easy — pure deterministic test suites.*
- **D-06 (Opt-In Bounded `@pytest.mark.integration` Live Eval & Red-Team Suites):** Live `TrajectoryEvaluator`, `ToolParameterAccuracyEvaluator`, `ActorSimulator`, and `RedTeamExperiment` (`CrescendoStrategy`, `GoatStrategy`, `PairStrategy`) tests in `tests/evals/` carry `@pytest.mark.integration` and are gated on `STRANDS_EVAL_LIVE=1` plus available provider credentials, using cost-bounded smoke defaults (`max_turns=3`, configurable via `scripts/evals/driver.py` flags for deep manual runs). — *Reversibility: easy — opt-in smoke marker + CLI overrides.*

### Reporting & Documentation
- **D-07 (Structured Stdout Summary & Opt-In Scrubbed JSON Report Export):** `scripts/evals/driver.py` prints a `sanitize_display`-safe summary to stdout by default and supports opt-in `--output <path>` JSON export written via `platform_io.atomic_write_text(..., mode=0o600, refuse_ancestors=2)` with `cost_context.scrub_credentials()` applied to all serialized strings (zero automatic repo/tmp writes). — *Reversibility: easy — isolated reporter helper.*
- **D-08 (Documentation):** Document `scripts/evals/driver.py`, offline `tests/evals/`, and opt-in `STRANDS_EVAL_LIVE=1` live eval/red-team workflows across all 6 providers in `docs/QUICKSTART.md` and `scripts/evals/README.md` (mirroring `scripts/uattest/README.md`). — *Reversibility: easy — documentation only.*

</decisions>

<canonical_refs>
## Canonical References

**Downstream agents MUST read these before planning or implementing.**

- `.planning/ROADMAP.md` — Phase 22 (`EVAL-01`) goal & success criteria (`lines 312-319`)
- `.planning/REQUIREMENTS.md` — `EVAL-01` (`line 47`)
- `.planning/INVARIANTS.md` — `D-24` (`strands_code_agent/` immutability), restricted-module hygiene, Peer Parity & CI gates
- `pyproject.toml` — `[dependency-groups] dev` (`lines 56-67`), ruff/xenon/import-linter targets (`lines 80-108`)
- `.github/workflows/gates.yml` — CI verification pipeline (`uv sync --locked --all-extras`, `pytest`, `ruff`, `xenon`, `lint-imports`)
- `tests/conftest.py` — `_PROVIDER_ENV_VARS` hermetic fixture & `@pytest.mark.integration` exemption
- `scripts/uattest/driver.py` & `tests/rig/` — standalone `scripts/` driver + contract-test pattern
- `strands_code_cli/model/model_switch.py` — `resolve_harness_model(..., web_search=False, caching=False)`
- `strands_code_cli/platform_io.py` & `strands_code_cli/cost/cost_context.py` — `atomic_write_text()`, `scrub_credentials()`
- `strands_code_cli/entry/main.py` (`build_agent`), `strands_code_cli/policy/policy_gate.py` (`PolicyGateHandler`), `strands_code_cli/policy/codeact.py` (`CodeactStint`), `strands_code_cli/dispatch/review.py` (`collect_review_turn`), `strands_code_cli/routing/core.py` (`decide`), `strands_code_cli/memory/skills.py` (`SkillIndex`), `strands_code_cli/memory/memory_file.py` (`load_memory`)

</canonical_refs>

<deferred>
## Deferred Ideas

- **Phase 23 (`STRUCT-02`, `CLEANUP-02`):** Full 10-package DAG refactoring, monolith splits, `CC 20` reductions, and `v2.0` doc/shim resync.
- **Automated CI scheduled/nightly live red-team workflow:** Requires CI provider secrets and billing guardrails; left opt-in (`STRANDS_EVAL_LIVE=1` + manual CLI driver).
- **Optional extras (`strands-agents-evals[stickler]`, `[optimization]`):** Can be added later if structured-output similarity or prompt optimization experiments are introduced.

</deferred>

---

*Phase: 22-strands-evals-red-team-suite*
*Context gathered: 2026-11-28*
