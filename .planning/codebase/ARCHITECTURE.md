---
last_mapped_commit: fcf62da
last_mapped_at: 2026-11-28
---
# Architecture

**Analysis Date:** 2026-11-28

## System Overview

The repository contains two cleanly separated Python packages:

1. **`strands_code_agent/` (preserved upstream library, `D-24`):** Code-generation-first `CodeAgent(Agent)` + `Toolkit` + swappable `PythonInterpreter` backends (`SandboxedPythonInterpreter`, `ExecPythonInterpreter`, `AgentCorePythonInterpreter`). Kept unmodified against `upstream/main` (`ee42ea2`).
2. **`strands_code_cli/` (conversational CLI on `strands-harness`):** Strict 7-layer DAG architecture enforced in CI by 5 `import-linter` contracts (`[tool.importlinter]` in `pyproject.toml`), layering deny-first `PolicyGateHandler(InterventionHandler)` gating, `MontyPythonInterpreter` (`pydantic-monty`), 8-provider `/model`, `DecisionModel` `/route`, remote skill marketplaces, `/btw` parallel side channel, `/help`, `@file`/`/file`, `/review`, and Strands Box containment over `create_harness()`.

```text
Layer 1 (Root):    entry/          (main.py composition root, first_run.py preflight)
                     │
Layer 2 (Runtime): loop/           (core, pump [never imports core], btw, subagent, history, metrics, routing_hook, memory_review, steering)
                     │
Layer 3 (UI Cmds): dispatch/       (core, help, review, attachments, route_setup, model_picker, skills_cmd, memory_cmd, session_cmd)
                     │
Layer 4 (Containment Host): sandbox/ (box, providers, render, doctor, cli; + downward monty.py alias)
                     │
Layer 5 (Decision): routing/       (core, strategy, questions, validate, transports)
                     │
Layer 6 (Features): model/ | policy/ | memory/   (peers; never import loop/)
                     │
Layer 7 (Leaves):  cost/  | session/ | ui/       (independent leaves; console, output, choice, completer, stdin_guard)
                     │
Base Leaf:         platform_io.py  (stdlib-only atomic I/O, symlink refusal, has_unsafe_chars, disable_cwd_dotenv)
```

## Five `import-linter` Contracts (`pyproject.toml`)

1. **Strict 7-layer DAG hierarchy** — Dependencies strictly flow downward across `entry -> loop -> dispatch -> sandbox -> routing -> model | policy | memory -> cost | session | ui -> platform_io`.
2. **Entry package is composition-root-only** — No module in `strands_code_cli` imports `strands_code_cli.entry` (only `strands_code_cli -> strands_code_cli.entry.main`).
3. **Pure leaves are independent of each other** — `cost`, `session`, and `ui` never import one another.
4. **Feature packages never import loop** — `dispatch`, `sandbox`, `routing`, `model`, `policy`, and `memory` never import `loop`.
5. **loop.pump never imports loop.core** — Turn pumping (`pump.py`, `/btw` reaping, cancel chooser) stays cleanly decoupled from `run_loop`.

## Component Responsibilities (`strands_code_cli/`)

| Package | Modules & Core Responsibility |
|---|---|
| `entry/` | `main.py` builds agents (`create_harness()`, `context_manager="auto"`), wires Typer CLI + `box` subcommands, runs session resume; `first_run.py` runs provider-aware zero-AWS startup preflight. |
| `loop/` | `core.py` runs interactive `run_loop()`; `pump.py` manages worker turns, `ApprovalBroker` polling, and Ctrl-C cancel; `btw.py` runs parallel `/btw` side questions; `subagent.py` builds isolated child agents with Monty/policy cleanup; `history.py` handles `apply_model_action` & `RichHistory`; `metrics.py` records usage & flushes memory; `routing_hook.py` runs pre-turn routing; `memory_review.py` handles `/init`/revise flows; `steering.py` handles anytime stdin redirection. |
| `dispatch/` | `core.py` routes slash commands & delegates to `help.py` (`/help` declarative table), `review.py` (`/review` git diff collector), `attachments.py` (`@file`/`/file` resolution & confined read checks), `route_setup.py` (5-engine `/route setup`), `model_picker.py` (`/model`), `skills_cmd.py` (`/skills`), `memory_cmd.py` (`/memory`, `/init`), and `session_cmd.py` (`/resume`, `/forget`, `/diff`, etc.). |
| `sandbox/` | `box.py`, `providers.py`, `render.py`, `doctor.py`, `cli.py` generate host-only Strands Box `box.toml` + Dogwood `policy.dw` configs, resolve `uv`/Monty binary paths, and run diagnostics/launch (`monty.py` provides backward-compatible downward alias to `policy/monty.py`). |
| `routing/` | `core.py` executes fallback engine chain with `0.62` confidence / `0.04` tie-margin gate and two-call model+effort routing; `strategy.py` & `validate.py` load/validate `routing.yaml`; `questions.py` builds 64 KiB folded payloads; `transports.py` implements `DecisionModel` subclasses (`OpenRouter`, `Ollama`, `TypeSafe`, `DecisionsAPI`, `LLM`). |
| `model/` | `provider_id.py` (`provider_of`, `vendor_of`), `provider_config.py` (`config.yaml` persistence), `credentials.py` (`MODEL_API_KEY`/`META_API_KEY`/`META_BASE_URL`), `model_capabilities.py`, `resolve.py` (`resolve_harness_model`, `build_meta_model`, OpenAI/Gemini guards), `history.py` (`convert_history`, `prepare_resumed_history`, `"document"`/`reasoningSignature` stripping), `discovery.py` (live `/v1/models` + tree builder), `model_switch.py` (capability predicates & switch orchestration). |
| `policy/` | `core.py` loads/evaluates TOML `[[allow]]`/`[[deny]]` rules + protected/sensitive path floors; `policy_gate.py` implements `PolicyGateHandler(InterventionHandler)` (`id(agent)` + `read_only_agents` + `ApprovalBroker` + `BatchState` SHA-256 + unified diff headers); `monty.py` provides `MontyPythonInterpreter` (`pydantic-monty` worker pool); `codeact.py` manages `CodeactStint` & host callbacks (`codeact_read`/`write`/`edit`/`shell`); `diff_gate.py`, `mode.py`, `scope.py`, `tool_use_guard.py` (`RejectCallerToolUseHook`, CVE-2026-18830). |
| `memory/` | `memory_file.py` (`STRANDS.md` + `.agent/MEMORY.md` atomic reads/writes); `memory_modes.py` (`CurateQueue`, `InitState`, `ReviseState`, `scan_repo`); `skills.py` (`SkillIndex` local + marketplace namespaces); `marketplace.py`, `_catalog.py`, `_github.py`, `_archive.py`, `_lock.py` (pure-HTTPS marketplace install/update/sync with SHA-256 lockfiles). |
| `cost/` | `cost_context.py` (inclusive/exclusive cache pricing tables, `scrub_credentials`, token estimation, `/cost` & `/context` formatting), `live_pricing.py` (24h cached AWS Price List, OpenRouter, LiteLLM, Anthropic metadata), `reported_cost.py` (stream usage capture & side-model HTTP client isolation). |
| `session/` | `session_index.py` (UUID & prefix session lookup, atomic `0o600` index/title persistence, `/forget` teardown). |
| `ui/` | `console.py` (`RENDER_LOCK`, `print_plain`, `sanitize_display`, `sanitize_multiline`), `output.py` (`prompt_inline`, `clear_terminal`, `usage_end`), `choice.py` (`radio_choice`), `completer.py` (`SlashCompleter`, `AtFileCompleter`), `stdin_guard.py` (`StdinGuard`). |
| `platform_io.py` | Dependency-free stdlib leaf: `atomic_write_text`, `ensure_private_dir`, `refuse_symlink`, `has_unsafe_chars`, `reject_json_constant`, `nonempty_env`, `is_in_strands_box`, `disable_cwd_dotenv`. |

---
*Architecture resynced for v2.0 Phase 23: 2026-11-28*
