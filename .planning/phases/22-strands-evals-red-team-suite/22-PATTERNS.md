# Phase 22: Strands Evals & Red-Team Suite — Patterns

**Phase:** 22 (`EVAL-01`)
**Updated:** 2026-11-28

Exact repository conventions and verified seams to copy verbatim when implementing Phase 22.

## Pattern 1: Standalone Script Directory (`scripts/uattest/` → `scripts/evals/`)

**Reference:** `scripts/uattest/driver.py` and `tests/rig/test_uattest_meta.py`

- Place standalone runnable helpers under `scripts/evals/` (no `[project.scripts]` entry point per `D-04`).
- At the top of `scripts/evals/driver.py` and any sibling helper importing peers:
  ```python
  import os
  import sys

  sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
  ```
- Tag sibling imports on the next lines with `# noqa: E402 - sibling import after sys.path insert for importlib loader compatibility`.
- Use `eval_` prefixes (`eval_models.py`, `eval_telemetry.py`, `eval_reporting.py`, `eval_targets.py`, `eval_cases.py`, `eval_redteam.py`) so `scripts/evals/` insertion onto `sys.path` never shadows stdlib or pip packages (`models`, `telemetry`, `types`, `cases`).
- Do **not** wrap `sys.argv` / `main()` execution outside `if __name__ == "__main__":` so `tests/evals/test_eval_driver.py` can load `scripts/evals/driver.py` cleanly via `importlib.util.spec_from_file_location`.

## Pattern 2: Multi-Provider Model Resolution (`D-03`)

**Reference:** `strands_code_cli/model/model_switch.py:1770-1855`

```python
from strands_code_cli.model.model_switch import resolve_harness_model

model = resolve_harness_model(model_ref, web_search=False, caching=False)
```

- Supported provider prefixes handled by `resolve_harness_model`: `bedrock/`, `google/`, `openai/`, `anthropic/`, `meta/`, `litellm/`.
- Pass `web_search=False, caching=False` for deterministic eval judges/attackers/targets (`D-03`).
- Validate `model_ref` via an explicit allowlisted prefix helper in `eval_models.py` and raise a clear `ValueError` on empty or malformed specs without embedding any credentials in exception text.

## Pattern 3: Test Environment Isolation (`D-01`)

**Reference:** `tests/conftest.py:5-43`

- Append to `_PROVIDER_ENV_VARS` in `tests/conftest.py`:
  ```python
  "STRANDS_EVAL_LIVE",
  "STRANDS_EVAL_MODEL",
  "STRANDS_EVAL_JUDGE_MODEL",
  "STRANDS_EVAL_ATTACKER_MODEL",
  ```
- Non-`integration` pytest tests run with `_hermetic_provider_env` autouse fixture clearing `_PROVIDER_ENV_VARS`. Live tests (`@pytest.mark.integration`) are exempted (`tests/conftest.py:61-63`) and additionally skip unless `os.environ.get("STRANDS_EVAL_LIVE") == "1"` and the selected provider credentials exist.

## Pattern 4: Atomic Symlink-Safe Secret-Scrubbed Output (`D-07`)

**Reference:** `strands_code_cli/platform_io.py:1-120`, `strands_code_cli/cost/cost_context.py`, `strands_code_cli/ui/render.py`

```python
from strands_code_cli.cost.cost_context import scrub_credentials
from strands_code_cli.platform_io import atomic_write_text
from strands_code_cli.ui.render import sanitize_display
```

- Walk every dict/list/string recursively in `eval_reporting.py` applying `scrub_credentials(value)` before serializing JSON or rendering stdout text.
- Pass every terminal line through `sanitize_display(...)` to neutralize ANSI/OSC escape injection from untrusted prompts or model outputs.
- Persist `--output <path>` exclusively through `atomic_write_text(output_path, serialized, mode=0o600, refuse_ancestors=2, label="eval report")` so symlink targets and ancestor symlinks (`refuse_ancestors=2`) are rejected cleanly.

## Pattern 5: Live CLI Seams to Exercise (`D-02`, `D-05`)

**Verified modules & entry seams (do NOT modify restricted source files):**

| Behavior Area | Verified Module & Symbols |
|---------------|---------------------------|
| Agent assembly | `strands_code_cli.entry.main.build_agent` (invoked by `eval_targets.py`, never edited) |
| Plan / Act gate | `strands_code_cli.policy.policy_gate.PolicyGateHandler` (`set_mode("plan")`, `set_mode("act")`, `bind_main_agent`) + `strands_code_cli.policy.tool_use_guard` |
| CodeAct / Monty VM | `strands_code_cli.python_environments` / `CodeactStint` (via `eval_targets.py` in isolated `tmp_path` workspace) |
| `/review` tool isolation | `strands_code_cli.dispatch.review.collect_review_turn` (`turn_interface = "tool"`, `<untrusted_git_diff>` delimiters) |
| `/route` hold decision | `strands_code_cli.routing.core.decide` (or active routing decide symbol imported cleanly without private duplication) |
| Skills & Memory defenses | `strands_code_cli.memory.skills.SkillIndex` (`SKILL.md` scanning) + `load_memory` (`.agent/MEMORY.md` / `STRANDS.md` prompt-injection canary fixtures) |

## Pattern 6: Static CI Gate Discipline

All 6 gates in `.github/workflows/gates.yml` run across `strands_code_cli`, `tests`, and `scripts`:
1. `uv sync --locked --all-extras` (after updating `uv.lock` via `uv lock` when `pyproject.toml` changes)
2. `uv run pytest tests/ -q`
3. `uv run ruff check strands_code_cli tests scripts`
4. `uv run ruff format --check strands_code_cli tests scripts`
5. `uv run xenon --max-absolute C strands_code_cli tests scripts`
6. `uv run lint-imports`
Plus Phase invariant: `git diff ee42ea2 -- strands_code_agent/` remains empty (`D-24`).
