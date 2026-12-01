---
last_mapped_commit: fcf62da
last_mapped_at: 2026-11-28
---
# Technology Stack

**Analysis Date:** 2026-11-28

## Languages

- Python >=3.11 (`requires-python = ">=3.11"` in `pyproject.toml`, classifiers `3.11`–`3.13`) — upstream-preserved library code in `strands_code_agent/`, conversational CLI in `strands_code_cli/`, tests in `tests/`, operational harnesses/evals in `scripts/`
- No TypeScript, JavaScript, or Node runtime dependencies

## Runtime & Package Management

- `uv` (`uv sync --locked --all-extras`) with checked-in `uv.lock`
- Hatchling (`[build-system]` in `pyproject.toml`) building `strands-code-agent` `0.6.0` and exposing the `strands-code` console script (`strands_code_cli.entry.main:main`)

## Core Dependencies (`pyproject.toml`)

- `strands-agents>=1.68.0` — Core SDK (`Agent`, `InterventionHandler`, `HookProvider`, `Model.model_info`, `InjectedBlock`, `DecisionModel`, MCP client, OTel tracing)
- `strands-harness>=0.6.0` — Agent harness (`create_harness()`, `AgentSkills`, `ContextManager`, built-in file/shell/web tools, vended subagent factory)
- `pydantic-monty` (`==0.0.23` pinned by `strands-harness 0.6.0`) — Crash-isolated Rust Python VM (`MontyPythonInterpreter` in `strands_code_cli/policy/monty.py`) backing CLI `python_repl` and `CodeactStint`
- `httpx>=0.27` — Async/sync HTTP client (`follow_redirects=False`) for decision routing transports, live pricing catalogs, and GitHub skill marketplaces
- `mcp>=1.30.0` — Model Context Protocol client dependency
- `smolagents>=1.24.0` — Sandboxed execution backend retained solely for untouched library `strands_code_agent/python_environments/local_sandboxed.py` (`D-24`)
- `jinja2>=3.0` — System-prompt templating inside `strands_code_agent/code_agent.py`
- `rich>=13.0` — Terminal rendering (`strands_code_agent/callback_handler.py`, `strands_code_cli/ui/console.py`)
- `pyyaml>=6.0` — Config, routing strategy, model capability, marketplace, and memory frontmatter parsing (`yaml.safe_load`)
- `typer>=0.27.2` — CLI entrypoint and `strands-code box init|doctor|run` subcommands (`strands_code_cli/entry/main.py`)
- `prompt-toolkit>=3.0.53` — Interactive prompt loop & fuzzy autocomplete (`SlashCompleter`, `AtFileCompleter`)
- `platformdirs>=4.11.12` — Cross-platform XDG config/data/cache resolution (`strands-code`, `strands-box`)

## Optional Provider Extras (`[project.optional-dependencies]`)

- `agentcore` — `boto3>=1.35.0` (Bedrock discovery & optional `AgentCorePythonInterpreter`)
- `litellm` — `litellm>=1.104` (`litellm/` routing & OpenRouter/exotic models)
- `gemini` — `strands-agents[gemini]` (`google/` Gemini & Vertex)
- `openai` — `strands-agents[openai]`, `openai>=2.0.0` (`openai/` Responses & Chat APIs)
- `anthropic` — `strands-agents[anthropic]` (`anthropic/` direct Messages API)
- `meta` — `strands-agents[openai]`, `openai>=2.0.0` (`meta/` Muse adapter via `OpenAIResponsesModel`)
- `ollama` — `strands-agents[ollama]` (`ollama/` local models)

## Dev, Quality & Eval Tooling (`[dependency-groups] dev`)

- `pytest>=8` (`addopts = "-m 'not integration'"` in `pyproject.toml`)
- `strands-agents-evals>=1.13.2` (`1.13.2` locked; dev-only evals + `ActorSimulator` + `RedTeamExperiment` under `scripts/evals/` & `tests/evals/`)
- `ruff>=0.17.1` (`target-version = "py311"`, `select = ["E", "F", "I"]`, `ignore = ["E501"]`, excludes `strands_code_agent`)
- `radon>=6.0.1` & `xenon>=0.9.3` (CI-enforced `xenon --max-absolute B`, `CC <= 10` across `strands_code_cli`, `tests`, `scripts`)
- `import-linter>=2.15` (5 CI-enforced contracts across the 7-layer DAG in `[tool.importlinter]`)
- `numpy`, `pandas`, `matplotlib`, `seaborn`, `scipy` (toolkit wiring test runtime deps for `strands_code_agent`)

## Configuration & Storage

- User defaults: `~/.config/strands-code/config.yaml` (`model`, `base_url`, `api_mode`, `codeact`, `diff_mode`, `memory_mode`) via `strands_code_cli/model/provider_config.py`
- Routing strategy: `./.agent/routing.yaml` (repo) and `~/.config/strands-code/routing.yaml` (user) via `strands_code_cli/routing/strategy.py`
- Security policy: `./.agent/policy.toml` and `~/.config/strands-code/policy.toml` via `strands_code_cli/policy/core.py`
- Strands Box configs: host-only `~/.config/strands-box/repos/<slug>-<hash8>/{box.toml,policy.dw}` (`0o700`/`0o600`)
- Marketplaces & lockfile: `~/.config/strands-code/marketplaces.yaml` + repo `./.agent/skills-marketplaces/` & `./.agent/skills-lock.json`
- Sessions & memory: `./.agent/sessions/`, `STRANDS.md`, `./.agent/MEMORY.md`, `./.agent/skills/`

## CI / Workflows

- `.github/workflows/gates.yml` — Runs `uv sync --locked --all-extras`, `pytest tests/ -q`, `ruff check`, `ruff format --check`, `xenon --max-absolute B strands_code_cli tests scripts`, `lint-imports` (`5/5`), and dead-OKF absence guard
- `.github/workflows/publish.yml` — Release-to-PyPI pipeline (`python -m build` + trusted publishing)

---
*Stack resynced for v2.0 Phase 23: 2026-11-28*
