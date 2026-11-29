# Phase 22: Strands Evals & Red-Team Suite — Discussion Log

**Date:** 2026-11-28
**Requirement:** `EVAL-01`
**Status:** Locked (`D-01`–`D-08`)

---

## Peer Parity Matrix

Verified against `HEAD` `f68019f` before posing design questions:

| Axis | Default Unit Suite (`tests/`) | Live Integration (`@pytest.mark.integration`) | Live UAT Rig (`scripts/uattest/` + `tests/rig/`) | Phase 22 Target (`scripts/evals/` + `tests/evals/`) |
| :--- | :--- | :--- | :--- | :--- |
| **Dependencies** | `[dependency-groups] dev` (`pyproject.toml:56-67`) | Optional provider extras | Dev + tmux | `strands-agents-evals>=1.10` strictly in `[dependency-groups] dev` |
| **AWS / Network Posture** | Zero creds, hermetic `tests/conftest.py` | Opt-in provider env + `-m integration` | Manual live tmux run | Offline CI tests hermetic (zero creds); live evals/red-team under `@pytest.mark.integration` + CLI driver |
| **Static Gates** | `ruff` + `xenon <= C` + `lint-imports` | Same | Same (`scripts/` + `tests/rig/` contracts) | Same (`scripts/evals/` + `tests/evals/` under all 6 CI gates; `D-24` pristine `strands_code_agent/`) |
| **Model Resolution** | Fake/stub models | `resolve_harness_model()` (Phases 14–17) | Live CLI `--model` | Unified across 6 providers (`bedrock/`, `google/`, `openai/`, `anthropic/`, `meta/`, `litellm/`) |
| **Secret Isolation** | `_PROVIDER_ENV_VARS` scrubbed | Exempted from scrub | Isolated `XDG_CONFIG_HOME` | Add `STRANDS_EVAL_*` env vars to `conftest.py` `_PROVIDER_ENV_VARS` |

---

## Decision Q&A Record

- **Q1 (SUT Target Harness Seam):** Selected **(Recommended) In-process CLI agent/loop factories + `StrandsInMemorySessionMapper` / OTel `InMemorySpanExporter`** over subprocess/tmux driver (`D-02`).
- **Q2 (Judge & Attacker Model Resolution):** Selected **(Recommended) Reuse `strands_code_cli.model.model_switch.resolve_harness_model(..., web_search=False, caching=False)` across all 6 providers** for full parity with Phase 17 `LLMDecisionModel` (`D-03`).
- **Q3 (CLI Runner Exposure):** Selected **(Recommended) Standalone driver script (`uv run python scripts/evals/driver.py ...`) with offline contract tests in `tests/evals/`**, preserving dev-only dependency isolation (`D-04`).
- **Q4 (Report Output & Secret Safety):** Selected **(Recommended) Structured stdout summary by default + opt-in `--output <path>` JSON export** via `platform_io.atomic_write_text()` + `scrub_credentials()` (`D-07`).
- **Q5 (Live Integration Guard & Turn Budget):** Selected **(Recommended) Gate live `@pytest.mark.integration` evals on `STRANDS_EVAL_LIVE=1` (plus provider creds) with bounded smoke defaults (`max_turns=3`)** (`D-06`).
