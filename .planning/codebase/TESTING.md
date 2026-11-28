---
last_mapped_commit: fcf62da
last_mapped_at: 2026-11-28
---
# Testing Patterns

**Analysis Date:** 2026-11-28

## Test Framework & CI Gates

- **Runner:** `pytest>=8` with `addopts = "-m 'not integration'"` (`pyproject.toml`).
- **Hermetic Isolation (`tests/conftest.py`):** Automatically scrubs `_PROVIDER_ENV_VARS` (all API keys, `AWS_*`, `OPENROUTER_*`, `TYPESAFE_API_KEY`, `JEV_API_KEY`, `GITHUB_TOKEN`, `STRANDS_BOX_*`, `MONTY_BIN`, `STRANDS_EVAL_*`, etc.) and isolates `XDG_CONFIG_HOME` / `XDG_DATA_HOME` / `XDG_CACHE_HOME` into per-session temp directories outside `tmp_path` so local credentials or configs never leak into tests. (Unset proxy env vars when running stub HTTP server tests locally: `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q`.)
- **6 CI Gates (`.github/workflows/gates.yml`):**
  1. `uv run pytest tests/ -q`
  2. `uv run ruff check strands_code_cli tests scripts`
  3. `uv run ruff format --check strands_code_cli tests scripts`
  4. `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts` (`CC <= 10`)
  5. `uv run --group dev lint-imports` (5 contracts over 7-layer DAG)
  6. Dead-OKF absence check (+ `uv lock --check` & empty `git diff ee42ea2 -- strands_code_agent/`)

## Suite Structure (`tests/`)

| Subdirectory | Coverage Scope |
|---|---|
| `tests/agent/` | Untouched `strands_code_agent/` (`CodeAgent`, `Toolkit`, `Sandboxed`/`Exec`/`AgentCore` interpreters, `mcp`, `search`, `utils`, `test_readme_examples.py`) |
| `tests/policy/` | `PolicyConfig`, `PolicyGateHandler`, `ApprovalBroker`, `BatchState`, `ModeState`, `scope`, `diff_gate`, `codeact`, `monty` (`MontyPythonInterpreter`), `tool_use_guard` (`RejectCallerToolUseHook`) |
| `tests/model/` | `provider_id`, `model_capabilities`, `model_switch` (8 providers, `convert_history`, `prepare_resumed_history`, `"document"`/`reasoningSignature`, live discovery, `meta/` adapter, OpenAI/`bedrock-mantle` effort matrix) |
| `tests/routing/` | `strategy`, `validate`, `transports` (`DecisionModel`, `Uncertain` hold, `64 KiB` fit, loopback suppression), `routing` chain, calibration (`route-probe.py`) |
| `tests/cost/` | `cost_context` (inclusive/exclusive cache pricing, `scrub_credentials`, restricted-module hygiene), `live_pricing`, `reported_cost` |
| `tests/memory/` | `memory_file`, `memory_modes` (`CurateQueue`, `InitState`, `ReviseState`, `scan_repo`), `skills`, `marketplace` (`skills-lock.json`, atomic swap, deny-first unpack) |
| `tests/dispatch/` | Slash command dispatch (`help`, `review`, `attachments`, `router_setup`, `router_btw`, `cli_entry`) |
| `tests/loop/` | `btw` parallel execution & teardown, `idle_multiplex`, `plan_cancel`, `loop_cancel`, `loop_routing`, `loop_attachments`, `loop_review`, `steering`, `repl_history` |
| `tests/entry/` | `first_run` multi-provider preflight, `session_resume`, `subagent` |
| `tests/sandbox/` | `box` (`box.toml` + `policy.dw` generation, egress profiles, Linux diagnostics), `box_cli`, `monty` (`MontyPythonInterpreter` crash/timeout/memory/OOM/teardown) |
| `tests/session/` & `tests/ui/` | `session_index` & prefix resume/kill recovery; `choice`, `output`, `console`, `attachments` |
| `tests/rig/` | Offline scenario contracts for `scripts/uattest/` (`upstream`, `gemini`, `openai_anthropic`, `meta`, `routing`, `native`, `cost`, `side`, `codeact`) |
| `tests/evals/` | Offline deterministic/mocked-judge `Experiment` & canary tests (`test_eval_{infra,offline,driver}.py`) + opt-in live suite (`test_eval_live.py`, requires `STRANDS_EVAL_LIVE=1`) |

## Operational Evals & UAT Harnesses (`scripts/`)

- **Evals (`scripts/evals/`):** `uv run python scripts/evals/driver.py --offline` runs the offline behavioral & canary eval suite; `--suite redteam --offline/--live` runs bounded (`max_turns=3`) `Crescendo`/`Goat`/`Pair` red-team scenarios.
- **Interactive UAT Rigs (`scripts/uattest/`):** Standalone tmux scenario scripts (`u1..u3`, `g1`, `o1`, `an1`, `m1`, `r1..r4`, `n1..n4`, `c*`, `s*`, `ca*`) verified offline via `tests/rig/`.
- **Complexity Convention:** Keep every test method and helper `CC <= 10` (`xenon B`) — remember `radon` counts each `assert`, comprehension, `if`, and `for`, so prefer `@pytest.mark.parametrize`, focused helper `_assert_*` functions, or splitting multi-scenario methods without weakening assertions.

---
*Testing resynced for v2.0 Phase 23: 2026-11-28*
