# Strands Code

A Claude Code / Codex-class coding CLI built on the [Strands harness](https://github.com/strands-agents/harness-sdk).
Forked from [aws-samples/sample-strands-code-agent](https://github.com/aws-samples/sample-strands-code-agent);
its agent library is preserved underneath, and a deny-first CLI is layered on top:
session-sticky Plan/Act, gated tools, skills, repo memory, and a `/btw` side channel.

> Experimental: tracks fast-moving upstream (`strands-agents`, `strands-harness`). Expect churn; wrappers stay thin on purpose.

## Design directives

1. **Harness-first, gaps-only.** Adopt `strands-harness` (`create_harness()`) for tools, sessions, skills, memory, context management, and effort presets. Build only genuine CLI gaps: slash commands, permissions UX, file picker, memory-tier backends.
2. **Deny-first tool-calling.** Gated file/shell tools are the default action interface: every side effect passes a deny-first approval prompt that fails closed on ambiguity. Code-generation-first (CodeAct) is available as an opt-in interface (`--codeact` / `/codeact`, backed by `pydantic-monty`) — never mandatory, never the default.
3. **AWS-optional, never AWS-required.** Bedrock (LLM, KB memory, embeddings) and AgentCore are first-class *choices* behind config flags. Defaults are local: file sessions, markdown memory, sandboxed interpreter. The `agentcore` extra stays optional.
4. **Tiered memory.** Local markdown files by default (offline, private), all behind one memory seam. (Heavy recall backends evaluated and rejected: Hindsight's Postgres + background loop too heavy for a coding harness; OpenViking's AGPL server rejected.)
5. **Loose dependencies, thin wrappers.** No upper pins during the experimental phase; upstream syncs via the `upstream` remote.

Details: [docs/competitive-gap-analysis.md](docs/competitive-gap-analysis.md).

## Quick start

```bash
uv sync                   # project-local .venv + lockfile, incl. strands-harness
```

Full run guide: [docs/QUICKSTART.md](docs/QUICKSTART.md).

## Run the CLI

From this repo:

```bash
uv run strands-code
```

From any other directory (sessions stay local to that directory):

```bash
uv run --project <path-to-repo> strands-code
```

Sessions live in `./.agent/sessions` relative to your working directory —
`cd` into the repo you want to work on, then launch. Resume with
`strands-code --session-id <uuid>` or the picker at launch.

First run resolves credentials for the selected or auto-picked provider
(`GOOGLE_API_KEY`/`GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`,
`MODEL_API_KEY`/`META_API_KEY`, `OPENROUTER_API_KEY`, or Amazon Bedrock),
stopping before touching session directories if missing (exit 2); provider
model choices persist to `~/.config/strands-code/config.yaml` via `/model`.

REPL basics: type an ask, keep asking — one conversation. `/help`, `/resume`,
`/rename`, `/forget`, `/model`, `/cost [refresh|table]`, `/compact`,
`/clear`, `/context`, `/mode`, `/approve`, `/diff`, `/search`,
`/policy`, `/skills`, `/init`, `/memory`, `/btw`, `/route`,
`/codeact`, `/file`, `/review`, `/exit` work (plus `@file` inline
fuzzy attachments);
unknown `/slash` shows a usage hint. Ask a side question mid-task with
`/btw` — the main task keeps running. Ctrl-C cancels a running task
(asks which when main + side both run), Ctrl-D exits with state saved.
See `docs/QUICKSTART.md` for provider extras (`gemini`, `openai`,
`anthropic`, `meta`, `ollama`, `litellm`, `agentcore`), Strands Box
(`strands-code box init|doctor|run`), remote skill marketplaces, and
live-pricing sources behind `/cost`.

## Library use

```python
from strands_code_agent import CodeAgent

agent = CodeAgent()
response = agent("What is 2 ** 10?")
```

The agent receives a `python_repl` tool automatically and solves tasks by writing and executing Python code.

## Library essentials

| Piece | What it is |
|---|---|
| `CodeAgent` | `strands.Agent` subclass; auto-registers `python_repl`, assembles the system prompt from toolkits (`strands_code_agent/code_agent.py`). Extra tools via `tools=[...]`; model etc. via `**kwargs`. |
| `Toolkit` | Domain bundle: `libraries` → interpreter allowlist, `initialization_code` → REPL preamble, `usage_instructions` → prompt guidance, `domain_specific_code` → auto-imported + documented symbols. Ships `VISUALIZATION_TOOLKIT`, `DATA_ANALYSIS_TOOLKIT`. |
| Interpreters | `SandboxedPythonInterpreter` (default, allowlisted), `ExecPythonInterpreter` (trusted, unrestricted), `AgentCorePythonInterpreter` (remote Bedrock AgentCore sandbox; needs `uv sync --extra agentcore` + AWS creds). Selected via `python_interpreter_class`. |
| Callback | `CodeAgentCallbackHandler`: Rich terminal rendering (code highlighting, Markdown/JSON detection). |

```python
from strands_code_agent import CodeAgent, Toolkit
from strands_code_agent.toolkits import DATA_ANALYSIS_TOOLKIT, VISUALIZATION_TOOLKIT

agent = CodeAgent(
    system_prompt="You are a data analyst.",
    toolkits=[DATA_ANALYSIS_TOOLKIT, VISUALIZATION_TOOLKIT],
)
```

## CLI status

Working today (**`v2.0` complete** — Phases 1–23 shipped and gated): resumable
multi-ask REPL with prefix `/resume` / `--session-id`, resume picker with
session deletion, `/forget` `/rename` `/exit`, `/help`, 8-provider `/model`
switching with history conversion (`gemini`, `openai`, `anthropic`, `meta`,
`bedrock`, `bedrock-mantle`, `litellm`, `ollama`), cache-aware `/cost`
and `/context` display, `/compact` `/clear`, Plan/Act modes (`/mode`,
`/approve`), anytime steering, gated `/diff` and read-only `/review` diffs,
`/search`, `@file` / `/file` gitignore-confined attachments, `/policy` with
standing rules, local skills + remote HTTPS marketplaces (`/skills` +
`skills-lock.json`), repo memory (`/init`, `/memory`), multi-provider zero-AWS
first-run gate, kill-safe `0o600` persistence, `/btw` parallel side channel,
`DecisionModel` routing (`/route`: `native`, `openrouter`, `local`,
`decisions_api`, `llm`, 1-RTT model+effort decisions, SAAR prefix-cache
economics, and turn-outcome escalation signals), crash-isolated Monty Rust Python VM
(`pydantic-monty` for `python_repl` and opt-in `--codeact` / `/codeact`),
Strands Box Linux containment (`strands-code box init|doctor|run` +
Dogwood `policy.dw`), `strands-agents-evals` regression & red-team suite
(`scripts/evals/`), and a strict 7-layer DAG enforced by 5 `import-linter`
contracts, `ruff`, and `xenon --max-absolute B` (`CC <= 10`).

For a detailed analysis of how the `v1.0` milestone was built by Muse Code using Muse Spark 1.3 under GSD Spec-Driven Development ($25.39 API spend across 2.27B tokens), see the [Initial Build Retrospective](docs/initial_build/RETROSPECTIVE.md).

## Upstream sync

```bash
git fetch upstream   # aws-samples/sample-strands-code-agent
git merge upstream/main
```

## Tests

```bash
uv run pytest tests/ -v
```

Live AgentCore tests need `uv sync --extra agentcore`, AWS credentials, and `AWS_REGION`.

## License

MIT-0. See [LICENSE](LICENSE).
