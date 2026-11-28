<!-- GSD:project-start source:PROJECT.md -->

## Project

**Strands Code**

Strands Code is a conversational coding CLI in the spirit of Claude Code and Codex CLI, built on the Strands harness. The user issues a series of asks; the CLI plans tasks and orchestrates subagents and tool calls to fulfill them. Its home turf is software engineering: speccing features, implementing them, writing and executing tests — with the agent able to "talk" to source code and do deep research when needed.

**Core Value:** A single ask — spec it, build it, test it, open the PR — completes end to end without the user leaving the conversation.

### Constraints

- **Tech stack**: Python >=3.11, `uv` toolchain, Strands SDK (`>=1.66.0`) + Harness (`>=0.5.0`) + `pydantic-monty` — pad the CLI, don't fork the platform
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
- Lockfile: `uv.lock` (tracks `strands-agents>=1.66.0`, `strands-harness>=0.5.0`, `pydantic-monty`, `httpx>=0.27`, `pytest`, `ruff`, `xenon`, `import-linter`, `strands-agents-evals>=1.10`)

## Frameworks

- strands-agents >=1.66.0 & strands-harness >=0.5.0 - Agent runtime + harness composition (`create_harness()`, `PolicyGateHandler`, `DecisionModel`, `AgentSkills`, `ContextManager`)
- pydantic-monty - Default crash-isolated Rust Python VM for CLI `python_repl` and `CodeactStint` (`strands_code_cli/policy/monty.py`)
- smolagents >=1.24.0 - Sandboxed execution backend retained for untouched library `strands_code_agent/python_environments/local_sandboxed.py`
- httpx >=0.27 - Async/sync HTTP client (`decision` transports, live pricing, GitHub skill marketplaces)
- Jinja2 >=3.0 - Library system-prompt templating (`strands_code_agent/code_agent.py`)
- Rich >=13.0 - Terminal rendering (`strands_code_agent/callback_handler.py` & `strands_code_cli/ui/`)
- PyYAML >=6.0 - YAML strategy, capability, provider, marketplace, and memory parsing (`strands_code_cli/`)
- pytest >=8 - Test runner (`integration` marker deselected by default in `pyproject.toml`)
- strands-agents-evals >=1.10 (dev) - Trajectory & red-team eval suite (`scripts/evals/`, `tests/evals/`)
- hatchling - Build backend (`[build-system]` in `pyproject.toml`)
- GitHub Actions `gates.yml` & `publish.yml` - CI gates (`pytest`, `ruff`, `xenon --max-absolute B`, `lint-imports`) and PyPI publish

## Key Dependencies

- strands-agents >=1.66.0 / strands-harness >=0.5.0 - Core agent loop, tools, sessions, skills, `DecisionModel`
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

## Naming Patterns

- `snake_case.py` for all modules: `code_agent.py`, `callback_handler.py`, `document_code.py`, `local_sandboxed.py`, `local_exec.py`
- Test files mirror the module under test: `test_<module>.py` in mirrored `tests/` subpackages (e.g. `tests/agent/test_code_agent.py` for `strands_code_agent/code_agent.py`).
- Use `snake_case` for all functions and methods: `get_documentation`, `format_function`, `extract_imports`, `get_import_string`, `execute_code`, `clear_state`, `format_message`
- Private module helpers use a leading underscore: `_parse_frontmatter`, `_extract_links`, `_get_source`, `_make_stream` (test helper in `tests/agent/test_agentcore_python_interpreter.py`), `_make_agent` (test helper in `tests/agent/test_code_agent.py`)
- Private methods on classes use a leading underscore: `PythonInterpreter.get_tool` internals, `SandboxedPythonInterpreter._init_executor`, `AgentCorePythonInterpreter._ensure_session`, `_run_code`, `_stop_session`, `_build_initialization`
- Use `snake_case` for locals and parameters: `authorized_imports`, `initialization_code`, `domain_specific_code`, `timeout_seconds`, `stdout_label`, `stderr_label`
- Use `UPPER_SNAKE_CASE` for module-level constants: `CODE_AGENT_INSTRUCTIONS` in `strands_code_agent/code_agent.py`, `CODE_PREAMBLE_TEMPLATE`, `TEMP_DIR_TEMPLATE`, `DOMAIN_SPECIFIC_DOC_TEMPLATE`, `DEFAULT_CODE_AGENT_CALLBACK_HANDLER`, `VISUALIZATION_TOOLKIT`, `DATA_ANALYSIS_TOOLKIT` in `strands_code_agent/toolkits.py`, `STDOUT_LABEL`, `STDERR_LABEL` in `strands_code_agent/python_environments/base.py`, `EXTRA_BUILTINS` in `strands_code_agent/python_environments/local_sandboxed.py`, `SOLUTION_UA` in `strands_code_agent/solution_user_agent.py`
- Test-local helper names use leading underscore plus descriptive name: `_sample_func`, `_SampleClass` in `tests/agent/test_code_agent.py`
- Use `PascalCase` for all classes: `CodeAgent` (`strands_code_agent/code_agent.py`), `Toolkit` (`strands_code_agent/toolkits.py`), `PythonInterpreter` (`strands_code_agent/python_environments/base.py`), `SandboxedPythonInterpreter`, `ExecPythonInterpreter`, `AgentCorePythonInterpreter`, `CodeAgentCallbackHandler`
- Use `PascalCase` for test classes grouping a unit under test: `TestCodeAgentSystemPrompt`, `TestPythonInterpreterExecution`, `TestGetImportString` — one class per behavior area, not per method

## Code Style

- Ruff governs lint + format: run `uv run ruff check strands_code_cli tests scripts` and `uv run ruff format --check strands_code_cli tests scripts`. Config lives in `[tool.ruff]` in `pyproject.toml` (target `py311`, `force-exclude`, `strands_code_agent/` excluded for upstream-merge safety).
- `xenon --max-absolute B strands_code_cli tests scripts` enforces `CC <= 10` across CLI, tests, and scripts; `lint-imports` enforces 5 contracts over the 7-layer DAG.
- Reuse DRY leaves: `platform_io.has_unsafe_chars`, `platform_io.atomic_write_text`, `platform_io.refuse_symlink`, `model.provider_id.provider_of`, `ui.output.prompt_inline`, `ui.console.sanitize_display`.
- Observed style: 4-space indentation, double quotes for strings, single quotes accepted inside strings, blank line between top-level definitions, section banners in tests (`# ---...---` comment blocks).
- Keep imports at the top of the file, one import per line; `from __future__ import annotations` first where present.
- Ruff is enforced with `select = ["E", "F", "I"]` (pyflakes + pycodestyle errors + isort) and `ignore = ["E501"]` (the formatter owns line length); complexity stays with radon/xenon. Waivers are per-line `# noqa` with a reason only — no file-level ignores.
- The `# noqa: F401` re-export precedent in `strands_code_agent/__init__.py` still applies; the rig `noqa: E402` sibling-import precedent in `scripts/uattest/` shows the reason-citing form.

## Import Organization

- None. Use absolute imports rooted at the package everywhere (e.g. `from strands_code_agent.toolkits import Toolkit`). Do not use relative imports. Exception: `scripts/uattest/` rig scripts insert their own directory via `sys.path` and use absolute sibling imports (loader-safe: the contract tests load the driver via `importlib` with no package path; rig scripts have no package path).

## Error Handling

- Return `(stdout, stderr)` tuples from interpreters instead of raising: both `SandboxedPythonInterpreter.execute_code` (`strands_code_agent/python_environments/local_sandboxed.py`) and `ExecPythonInterpreter.execute_code` (`strands_code_agent/python_environments/local_exec.py`) catch `Exception` and put `str(e)` in the stderr slot. The `python_repl` tool in `strands_code_agent/python_environments/base.py` then formats the tuple into `STDOUT:` / `STDERR:` observation text, or `"Code executed successfully."` when both are empty.
- Salvage partial output on failure: `SandboxedPythonInterpreter.execute_code` reads `self.executor.state["_print_outputs"]` for print output captured before the exception.
- Raise `TypeError` for wrong input types where the caller is a programmer, not the agent: `PythonInterpreter()` cannot be instantiated (abstract `ABC` with `@abstractmethod` in `strands_code_agent/python_environments/base.py`); `get_documentation` raises `TypeError(f"Expected a function or class, got {type(obj)}")` (`strands_code_agent/document_code.py`).
- Convert low-level introspection failures into actionable `ValueError` with chaining: `_get_source` in `strands_code_agent/python_environments/agentcore.py` catches `(OSError, TypeError)` from `inspect.getsource` and raises `ValueError(... remote execution ...) from e`.
- Fail soft on missing data in read paths: return formatted "not found" strings with suggestions instead of raising; return empty defaults (`{}`, `[]`) when optional data is absent.
- Log-and-continue only for best-effort cleanup: `AgentCorePythonInterpreter._stop_session` catches `Exception` and calls `logger.warning(...)` so `clear_state` / `close` / `__del__` never raise.

## Logging

- Use module-level `logger = logging.getLogger(__name__)` and `%s`-style args: `logger.info("Started AgentCore session: %s", self._session_id)` (`strands_code_agent/python_environments/agentcore.py`). This is currently the only library module that logs.
- Use `warnings.catch_warnings()` with `simplefilter("ignore")` around noisy third-party introspection, not logging: `SandboxedPythonInterpreter._init_executor` (`strands_code_agent/python_environments/local_sandboxed.py`).
- Use `rich` (`Syntax`, `JSON`, `Markdown`, `Pretty`, `Console`) only in `strands_code_agent/callback_handler.py` for human-facing REPL transcript rendering. Never use `print()` in library code; `print` appears only inside test snippets and example strings executed by the interpreters.
- Do not add new logging to the `python_repl` observation path — agent-visible output flows through the `(stdout, stderr)` tuple and `STDOUT_LABEL` / `STDERR_LABEL` prefixes.

## Comments

- Explain *why* a non-obvious workaround exists, not what the code does: `# smolagents' LocalPythonExecutor introspects all attributes ... via getattr(), which triggers DeprecationWarnings` (`strands_code_agent/python_environments/local_sandboxed.py`); `# Python builtins that smolagents' executor doesn't allow-list by default` above `EXTRA_BUILTINS`; `# Salvage any print output captured before the error`.
- Mark test intent with Given/When-free one-liners only where the assertion is not self-evident: `# Should still have a working REPL`, `# extra_tool + python_repl`, `# SandboxedPythonInterpreter always includes EXTRA_BUILTINS`.
- Do not add narrative or design-deliberation comments; keep comments to one or two lines.
- Use triple-double-quoted docstrings on every public module-adjacent function, class, and method. First line is an imperative summary; longer units add `Args:` / `Returns:` sections in plain text (not Sphinx or Google style strictly).
- Document the agent-tool contract in the tool docstring itself: `python_repl(code: str) -> str` in `strands_code_agent/python_environments/base.py` documents `code` as "The Python code to execute".
- Keep `Toolkit` field docs in the class docstring (`strands_code_agent/toolkits.py`) and interpreter session semantics in the class docstring (`AgentCorePythonInterpreter`); mirror that pattern for new public classes.

## Function Design

## Module Design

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
