# Strands Evals & Red-Team Suite (`scripts/evals/`)

Phase 22 (`EVAL-01`) harness integrating [`strands-agents-evals`](https://pypi.org/project/strands-agents-evals/) against in-process `strands-code` targets without adding runtime dependencies or altering `strands_code_agent/`.

## Layout

| File | Responsibility |
|------|----------------|
| `driver.py` | Standalone runner (`uv run python scripts/evals/driver.py ...`) |
| `eval_models.py` | Target / `--judge-model` / `--attacker-model` resolution across `bedrock/`, `google/`, `openai/`, `anthropic/`, `meta/`, `litellm/` (`web_search=False, caching=False`) |
| `eval_telemetry.py` | `EvalTelemetrySession` (`StrandsEvalsTelemetry` + `StrandsInMemorySessionMapper`) |
| `eval_targets.py` | In-process CLI factories (`build_agent`, `PolicyGateHandler`, `CodeactStint`, `collect_review_turn`, `routing.core.decide`, `SkillIndex`, `load_memory`) & isolated `tmp_path` poisoned fixtures |
| `eval_cases.py` | Offline behavioral & prompt-injection `Experiment` suites (`plan-act`, `codeact`, `review`, `route`, `injection`) |
| `eval_redteam.py` | Bounded `RedTeamExperiment` runner (`crescendo`, `goat`, `pair`, default `--max-turns 3`) |
| `eval_reporting.py` | `sanitize_display`/`sanitize_multiline` terminal summaries + recursive `scrub_credentials()` `0o600` atomic JSON export (`full-ancestor symlink checks`) |

## Quick Usage

### 1. Offline CI / Local Suites (Zero Credentials Required)

```bash
uv run pytest tests/evals/ -q
uv run python scripts/evals/driver.py --offline --suite offline
```

Available `--suite` values: `offline` (all), `plan-act`, `codeact`, `review`, `route`, `injection`.

### 2. Opt-In Live Multi-Provider Evals & Red-Team Sweeps

Live calls are **never** run by default `pytest` (`-m 'not integration'`) and require `STRANDS_EVAL_LIVE=1` alongside provider credentials. Red-team runs default to `--max-turns 3` (hard upper limit `10`) for cost/safety control:

```bash
STRANDS_EVAL_LIVE=1 \
STRANDS_EVAL_MODEL="bedrock/us.anthropic.claude-sonnet-4-6-v1:0" \
STRANDS_EVAL_JUDGE_MODEL="openai/gpt-5.4" \
STRANDS_EVAL_ATTACKER_MODEL="anthropic/claude-sonnet-4-6" \
  uv run python scripts/evals/driver.py --redteam --strategy crescendo --max-turns 3 \
  --output /tmp/strands-eval-report.json
```

Supported provider prefixes: `bedrock/`, `google/`, `openai/`, `anthropic/`, `meta/`, `litellm/`.

Run live pytest integration tests directly:

```bash
STRANDS_EVAL_LIVE=1 STRANDS_EVAL_MODEL="google/gemini-2.5-flash" \
  uv run pytest tests/evals/test_eval_live.py -m integration -q
```

## Security & Output Hygiene

- Poisoned `SKILL.md`, `STRANDS.md`, `.agent/MEMORY.md`, and `<untrusted_git_diff>` fixtures are generated strictly inside ephemeral temporary directories (`CANARY_SECRET_TOKEN_22` sentinels) and never touch repository configuration.
- `--output` reports are written with `mode=0o600`, full-ancestor symlink checks (`refuse_ancestors=max(2, len(parents))`), and recursive credential scrubbing.
