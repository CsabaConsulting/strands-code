<!-- GSD:project-start source:PROJECT.md -->

## Project

**Strands Code**

Strands Code is a conversational coding CLI in the spirit of Claude Code and Codex CLI, built on the Strands harness. The user issues a series of asks; the CLI plans tasks and orchestrates subagents and tool calls to fulfill them. Its home turf is software engineering: speccing features, implementing them, writing and executing tests — with the agent able to "talk" to source code and do deep research when needed.

**Core Value:** A single ask — spec it, build it, test it, open the PR — completes end to end without the user leaving the conversation.

### Constraints

- **Tech stack**: Python >=3.11, `uv` toolchain, Strands SDK (`>=1.68.0`) + Harness (`>=0.6.0`) + `pydantic-monty` (`0.0.23` pinned by harness) — pad the CLI, don't fork the platform
- **AWS posture**: AWS-optional, never AWS-required; `agentcore` stays an optional extra with lazy imports
- **Compatibility**: no upper pins during the experimental phase; resync upstream deliberately, not continuously

<!-- GSD:project-end -->

<!-- GSD:stack-start source:codebase/STACK.md -->

## Technology Stack

## Languages

- Python >=3.11 (`requires-python = ">=3.11"`): library code in `strands_code_agent/` (preserved untouched per `D-24`), CLI in `strands_code_cli/`, tests in `tests/`, scripts in `scripts/`
- None - No TypeScript, JavaScript, or other languages detected in the repo

## Runtime

- Python >=3.11 (classifiers cover 3.11–3.13; dev virtualenvs managed via `uv`)
- uv
- Lockfile: `uv.lock` (tracks `strands-agents>=1.68.0`, `strands-harness>=0.6.0`, `pydantic-monty`, `httpx>=0.27`, `pytest`, `ruff`, `xenon`, `import-linter`, `strands-agents-evals>=1.13.2`)

## Frameworks

- strands-agents >=1.68.0 & strands-harness >=0.6.0 - Agent runtime + harness composition (`create_harness()`, `PolicyGateHandler`, `DecisionModel`, `AgentSkills`, `ContextManager`)
- pydantic-monty - Default crash-isolated Rust Python VM for CLI `python_repl` and `CodeactStint` (`strands_code_cli/policy/monty.py`)
- smolagents >=1.24.0 - Sandboxed execution backend retained for untouched library `strands_code_agent/python_environments/local_sandboxed.py`
- httpx >=0.27 - Async/sync HTTP client (`decision` transports, live pricing, GitHub skill marketplaces)
- Jinja2 >=3.0 - Library system-prompt templating (`strands_code_agent/code_agent.py`)
- Rich >=13.0 - Terminal rendering (`strands_code_agent/callback_handler.py` & `strands_code_cli/ui/`)
- PyYAML >=6.0 - YAML strategy, capability, provider, marketplace, and memory parsing (`strands_code_cli/`)
- pytest >=8 - Test runner (`integration` marker deselected by default in `pyproject.toml`)
- strands-agents-evals >=1.13.2 (dev) - Trajectory & red-team eval suite (`scripts/evals/`, `tests/evals/`)
- hatchling - Build backend (`[build-system]` in `pyproject.toml`)
- GitHub Actions `gates.yml` & `publish.yml` - CI gates (`pytest`, `ruff`, `xenon --max-absolute B`, `lint-imports`) and PyPI publish

## Key Dependencies

- strands-agents >=1.68.0 / strands-harness >=0.6.0 - Core agent loop, tools, sessions, skills, `DecisionModel`
- pydantic-monty - Process-isolated Python REPL VM in `strands_code_cli/policy/monty.py`
- httpx >=0.27 - Decision API, pricing catalog, and GitHub marketplace client
- smolagents / Jinja2 / Rich / PyYAML / Typer / prompt-toolkit / platformdirs - CLI & untouched library deps
- Optional extras: `agentcore`, `litellm`, `gemini`, `openai`, `anthropic`, `meta`, `ollama`

## Configuration

- Provider & toggle defaults in `~/.config/strands-code/config.yaml` (`model`, `base_url`, `api_mode`, `codeact`, `diff_mode`, `memory_mode` in `model/provider_config.py`); routing strategy in `~/.config/strands-code/routing.yaml` or `./.agent/routing.yaml`; standing policy in `~/.config/strands-code/policy.toml` / `./.agent/policy.toml`
- AWS credentials resolve through the standard boto3 chain (skipped when `STRANDS_BOX=1` or non-Bedrock provider configured)
- `pyproject.toml` - Metadata, dependencies, 7 optional provider extras, dev group (`ruff`, `xenon`, `import-linter`, `strands-agents-evals`), `[tool.ruff]`, `[tool.importlinter]` (5 contracts)
- `uv.lock` - Pinned dependency tree

## Platform Requirements

- Python >=3.11 with `uv` (`uv sync --locked --all-extras`)
- Optional Strands Box (`0.3.1+`) Linux containment (`strands-code box init|doctor|run`)
- Package version `0.6.0` (`strands-code` console script at `strands_code_cli.entry.main:main`)

<!-- GSD:stack-end -->

<!-- GSD:conventions-start source:CONVENTIONS.md -->

## Conventions

- **Naming & layout:** `snake_case.py` across `strands_code_agent/`, `strands_code_cli/`, `tests/`, `scripts/`; test subpackages mirror `tests/<pkg>/`; functions/helpers use `snake_case` (single leading `_` for private); constants use `UPPER_SNAKE_CASE`; classes use `PascalCase`. Zero re-export barrel bloat in `strands_code_cli/` (`__init__.py` only calls `disable_cwd_dotenv()` and lazy-loads `main`, plus the `sandbox/monty.py` downward alias to `policy/monty.py`).
- **Lint, formatting & complexity gates:** `uv run ruff check` & `ruff format --check` (`target-version = "py311"`, `select = ["E", "F", "I"]`, `ignore = ["E501"]`, `strands_code_agent/` excluded); `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts` (`CC <= 10` repo-wide); `uv run --group dev lint-imports` (5 contracts over strict 7-layer DAG).
- **Mandatory DRY leaves:** Reuse `platform_io` (`atomic_write_text`, `ensure_private_dir`, `refuse_symlink`, `refuse_symlink_under_roots`, `has_unsafe_chars`, `reject_json_constant`, `nonempty_env`, `is_in_strands_box`, `disable_cwd_dotenv`, `APP_CONFIG_DIR_NAME`, `TRUTHY`, `REGION_RE`), `model/provider_id.py` (`provider_of`, `vendor_of`), `ui/console.py` (`print_plain`, `sanitize_display`, `sanitize_multiline`), and `ui/output.py` (`prompt_inline`).
- **Restricted-module hygiene (`tests/cost/test_cost_context.py`):** Zero `os.environ` / `os.getenv` tokens and zero unnegated `"budget"`, `"enforce"`, `"quota"`, or `"halt"` substrings across pure/restricted split modules in `entry/main.py`, `cost/cost_context.py`, `model/`, `dispatch/`, `loop/` (plus `strands_code_agent/utils.py`).
- **Upstream boundary (`D-24`) & library contract:** Keep `strands_code_agent/` byte-pristine relative to `ee42ea2`; library interpreters return `(stdout, stderr)` tuples without raising (`python_repl` formats `STDOUT:`/`STDERR:`), salvaging pre-error `_print_outputs`, and `CodeAgent` / `Toolkit` docstrings define the upstream prompt contract.

<!-- GSD:conventions-end -->

<!-- GSD:architecture-start source:ARCHITECTURE.md -->

## Architecture

- **`strands_code_agent/`** (preserved unmodified upstream library per `D-24`): `CodeAgent`, `Toolkit`, `PythonInterpreter` backends (`local_sandboxed`, `local_exec`, `agentcore`), `CodeAgentCallbackHandler`.
- **`strands_code_cli/`** (strict 7-layer DAG enforced by 5 `import-linter` contracts in `pyproject.toml`):
  - Layer 1 (`entry/`): `main.py` composition root + `first_run.py` provider preflight
  - Layer 2 (`loop/`): `core.py`, `pump.py`, `btw.py`, `subagent.py`, `history.py`, `metrics.py`, `routing_hook.py`, `memory_review.py`, `steering.py` (`pump` never imports `core`)
  - Layer 3 (`dispatch/`): `core.py`, `help.py`, `review.py`, `attachments.py`, `route_setup.py`, `model_picker.py`, `skills_cmd.py`, `memory_cmd.py`, `session_cmd.py`
  - Layer 4 (`sandbox/`): `box.py`, `providers.py`, `render.py`, `doctor.py`, `cli.py` (+ `monty.py` downward alias to `policy/monty.py`)
  - Layer 5 (`routing/`): `core.py`, `strategy.py`, `questions.py`, `validate.py`, `transports.py` (`DecisionModel` backends)
  - Layer 6 (`model/`, `policy/`, `memory/` — peer feature packages, never import `loop/`): `model/{model_switch,history,discovery,resolve,provider_config,provider_id,credentials,model_capabilities}.py`; `policy/{core,policy_gate,codeact,diff_gate,mode,monty,scope,tool_use_guard}.py`; `memory/{skills,marketplace,_archive,_catalog,_github,_lock,memory_file,memory_modes}.py`
  - Layer 7 (`cost/`, `session/`, `ui/` independent leaves + `platform_io.py` stdlib leaf): `cost/{cost_context,live_pricing,reported_cost}.py`; `session/session_index.py`; `ui/{choice,completer,console,output,stdin_guard}.py`

<!-- GSD:architecture-end -->

<!-- GSD:skills-start source:skills/ -->

## Project Skills

No project skills found. Add skills to any of: `.claude/skills/`, `.agents/skills/`, `.cursor/skills/`, `.github/skills/`, or `.codex/skills/` with a `SKILL.md` index file.
<!-- GSD:skills-end -->

<!-- GSD:workflow-start source:GSD defaults -->

## GSD Workflow Enforcement

Before using Edit, Write, or other file-changing tools, start work through a GSD command so planning artifacts and execution context stay in sync.

Use these entry points:

- `$gsd-quick` for small fixes, doc updates, and ad-hoc tasks
- `$gsd-debug` for investigation and bug fixing
- `$gsd-execute-phase` for planned phase work

Do not make direct repo edits outside a GSD workflow unless the user explicitly asks to bypass it.
<!-- GSD:workflow-end -->

<!-- GSD:profile-start -->

## Developer Profile

> Profile not yet configured. Run `$gsd-profile-user` to generate your developer profile.
> This section is managed by `generate-claude-profile` -- do not edit manually.
<!-- GSD:profile-end -->

## Cross-Cutting Invariants & Discussion Hygiene

Before running `/gsd-discuss-phase` or `/gsd-plan-phase`, follow [GEMINI.md](GEMINI.md) and [.planning/INVARIANTS.md](.planning/INVARIANTS.md):
- Present a Peer Parity Matrix before asking questions on any recurring cross-cutting axis (providers, routing engines, protected paths, persistence, `/cost`, CLI surface).
- Ask atomic, single-axis questions and justify any parity break explicitly.
- Apply the Horizontal Backport Rule when hardening shared patterns, and respect all static repo invariants (`strands_code_agent/` immutability, no `os.environ` in restricted modules, `xenon --max-absolute B` / `CC <= 10`, `lint-imports` 5 contracts).
- Before asking the user to pass/fail any UAT test in `/gsd-verify-work`, run the mandatory **Adversarial Pre-Check Loop** in [GEMINI.md](GEMINI.md) and [.planning/INVARIANTS.md](.planning/INVARIANTS.md) (check probe realism, bypass/edge inputs, sibling/peer parity, and cross-phase drift) and surface any gaps first.
