---
last_mapped_commit: fcf62da
last_mapped_at: 2026-11-28
---
# Codebase Structure

**Analysis Date:** 2026-11-28

## Directory Layout

```text
strands-code/
├── .github/workflows/
│   ├── gates.yml                 # CI gates: pytest, ruff check/format, xenon B, lint-imports, dead-OKF check
│   └── publish.yml               # PyPI release pipeline
├── strands_code_agent/           # Preserved upstream library (byte-pristine per D-24)
│   ├── __init__.py
│   ├── code_agent.py
│   ├── toolkits.py
│   ├── document_code.py
│   ├── imports.py
│   ├── callback_handler.py
│   ├── search_tool.py
│   ├── solution_user_agent.py
│   ├── utils.py
│   └── python_environments/      # base.py, local_sandboxed.py, local_exec.py, agentcore.py
├── strands_code_cli/             # Conversational CLI (strict 7-layer DAG)
│   ├── __init__.py               # Calls disable_cwd_dotenv() + lazy __getattr__("main")
│   ├── platform_io.py            # Stdlib leaf: atomic writes, symlink refusal, has_unsafe_chars
│   ├── entry/                    # Layer 1: main.py, first_run.py
│   ├── loop/                     # Layer 2: core.py, pump.py, btw.py, subagent.py, history.py,
│   │                             #          metrics.py, routing_hook.py, memory_review.py, steering.py
│   ├── dispatch/                 # Layer 3: core.py, help.py, review.py, attachments.py,
│   │                             #          route_setup.py, model_picker.py, skills_cmd.py,
│   │                             #          memory_cmd.py, session_cmd.py
│   ├── sandbox/                  # Layer 4: box.py, providers.py, render.py, doctor.py, cli.py,
│   │                             #          monty.py (downward re-export)
│   ├── routing/                  # Layer 5: core.py, strategy.py, questions.py, validate.py, transports.py
│   ├── model/                    # Layer 6: model_switch.py, history.py, discovery.py, resolve.py,
│   │                             #          provider_config.py, provider_id.py, credentials.py,
│   │                             #          model_capabilities.py
│   ├── policy/                   # Layer 6: core.py, policy_gate.py, monty.py, codeact.py,
│   │                             #          diff_gate.py, mode.py, scope.py, tool_use_guard.py
│   ├── memory/                   # Layer 6: skills.py, marketplace.py, _catalog.py, _github.py,
│   │                             #          _archive.py, _lock.py, memory_file.py, memory_modes.py
│   ├── cost/                     # Layer 7: cost_context.py, live_pricing.py, reported_cost.py
│   ├── session/                  # Layer 7: session_index.py
│   └── ui/                       # Layer 7: console.py, output.py, choice.py, completer.py, stdin_guard.py
├── tests/                        # Mirrored test suites (xenon --max-absolute B)
│   ├── conftest.py               # Hermetic env + XDG config/data/cache isolation
│   ├── test_platform_io.py
│   ├── agent/                    # Untouched library + README snippet tests
│   ├── cost/, dispatch/, entry/, loop/, memory/, model/, policy/, routing/, sandbox/, session/, ui/
│   ├── rig/                      # Offline scenario contract guards for scripts/uattest/
│   └── evals/                    # Offline CI + opt-in integration tests for scripts/evals/
├── scripts/
│   ├── route-probe.py            # Routing engine calibration probe CLI
│   ├── evals/                    # driver.py, eval_{cases,models,redteam,reporting,targets,telemetry}.py
│   └── uattest/                  # driver.py, uattest_lib.py, scenarios_*.py + README.md
├── docs/
│   ├── QUICKSTART.md             # User setup guide (8 providers, Box, Monty, skills, evals)
│   ├── ROUTING.md                # Decision routing setup, calibration & engines guide
│   ├── competitive-gap-analysis.md
│   ├── initial_build/RETROSPECTIVE.md
│   └── upstream/                 # Held/filed upstream issue/PR drafts & retirement notes
├── .planning/                    # GSD artifacts, milestones, codebase maps, INVARIANTS.md
├── pyproject.toml                # Package metadata, deps, extras, ruff, pytest, import-linter
├── uv.lock                       # Reproducible lockfile
├── AGENTS.md / GEMINI.md / README.md
└── LICENSE
```

## Where to Add New Code

- **New slash command or dispatch verb:** Add declaration to `strands_code_cli/dispatch/help.py` (single source for `/help` and `USAGE_HINT`), implement handler in a domain command module under `strands_code_cli/dispatch/`, wire in `dispatch/core.py`. Keep `feature -> loop` forbidden (`lint-imports`).
- **New model provider / routing engine / protected path:** Follow `.planning/INVARIANTS.md` § 3 checklists across all layers.
- **Shared file, env, or string safety helpers:** Add to `strands_code_cli/platform_io.py` so every layer can import cleanly.
- **Behavioral or security evals:** Add deterministic offline cases in `scripts/evals/eval_cases.py` + `tests/evals/test_eval_offline.py` and live `ActorSimulator`/`RedTeamExperiment` coverage in `scripts/evals/eval_redteam.py` + `tests/evals/test_eval_live.py`.

---
*Structure resynced for v2.0 Phase 23: 2026-11-28*
