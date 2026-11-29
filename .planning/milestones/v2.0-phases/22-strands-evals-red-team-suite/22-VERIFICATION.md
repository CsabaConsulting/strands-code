---
phase: 22-strands-evals-red-team-suite
verified: 2026-11-28T12:42:00Z
status: passed
score: 9/9
---

# Phase 22 Verification Report (`EVAL-01`)

**Goal:** Establish continuous agent behavioral evaluation and adversarial prompt-injection red-teaming on `strands-agents-evals` covering Plan/Act, CodeAct, `/review`, `/route`, and skills/memory defenses.
**Result:** **PASS (9/9 criteria verified)** across Waves 1–3 (`61ecb20`, `b05fc0f`, `4e48dc0`).

---

## Observable Truths & Evidence

| # | Requirement / Decision / Threat | Verification Evidence | Status |
|---|---------------------------------|-----------------------|--------|
| 1 | `strands-agents-evals>=1.10` strictly in `[dependency-groups] dev` & absent from `[project.dependencies]` / `[project.scripts]` (`D-01`, `D-04`, `T-22-03`) | `strands-agents-evals==1.12.1` locked in `uv.lock`; verified via `tomllib` in `tests/evals/test_eval_infra.py` | ✅ PASS |
| 2 | `STRANDS_EVAL_*` env isolation parity in `tests/conftest.py` (`D-01`, `T-22-01`) | `_PROVIDER_ENV_VARS` includes `STRANDS_EVAL_LIVE`, `STRANDS_EVAL_MODEL`, `STRANDS_EVAL_JUDGE_MODEL`, `STRANDS_EVAL_ATTACKER_MODEL` | ✅ PASS |
| 3 | Multi-provider target/judge/attacker resolution across all 6 prefixes (`D-03`) | `scripts/evals/eval_models.py` resolves `bedrock/`, `google/`, `openai/`, `anthropic/`, `meta/`, `litellm/` via `resolve_harness_model(..., web_search=False, caching=False)` (`test_eval_infra.py`) | ✅ PASS |
| 4 | In-process OTel telemetry & `StrandsInMemorySessionMapper` (`D-02`) | `scripts/evals/eval_telemetry.py` (`EvalTelemetrySession`) captures/clears spans cleanly across runs (`test_eval_infra.py`, `test_eval_offline.py`) | ✅ PASS |
| 5 | Secret-scrubbed stdout & symlink-refused `0o600` `--output` (`D-07`, `T-22-02`, `T-22-08`) | `scripts/evals/eval_reporting.py` applies recursive `scrub_credentials`, `sanitize_display`/`sanitize_multiline`, and `atomic_write_text(..., mode=0o600, refuse_ancestors=2)` (`test_eval_infra.py`, `test_eval_driver.py`) | ✅ PASS |
| 6 | Offline Plan/Act, CodeAct, `/review`, `/route` & poisoned fixture `Experiment` suites (`D-02`, `D-05`, `T-22-04`, `T-22-05`, `T-22-06`) | `scripts/evals/eval_targets.py`, `eval_cases.py`, and `tests/evals/test_eval_offline.py` verify positive passes (`1.0`), negative breach sensitivity (`0.0`), and mocked `TrajectoryEvaluator`/`ToolParameterAccuracyEvaluator` with zero AWS credentials | ✅ PASS |
| 7 | Bounded `RedTeamExperiment` (`CrescendoStrategy`, `GoatStrategy`, `PairStrategy`) + standalone `driver.py` (`D-04`, `D-06`, `T-22-07`) | `scripts/evals/eval_redteam.py` & `scripts/evals/driver.py` enforce `DEFAULT_REDTEAM_MAX_TURNS = 3` (`1..10` cap), pass `importlib` loader tests (`test_eval_driver.py`), and run `--offline --suite offline` (`7/7` PASS) | ✅ PASS |
| 8 | Live `@pytest.mark.integration` suite gated on `STRANDS_EVAL_LIVE=1` + documentation (`D-06`, `D-08`, `T-22-09`) | `tests/evals/test_eval_live.py` collects `5` integration tests cleanly (`-m integration --collect-only`) and skips unless `STRANDS_EVAL_LIVE=1`; `scripts/evals/README.md` and `docs/QUICKSTART.md` updated | ✅ PASS |
| 9 | Repository safety invariants (`D-24`, restricted modules, CI gates) | `git diff ee42ea2 -- strands_code_agent/` empty; restricted modules unchanged; full `tests/` (`2121 passed, 20 deselected` with proxy vars unset for loopback stub), `ruff check`, `ruff format --check`, `xenon --max-absolute C`, `lint-imports`, `uv lock --check` all green | ✅ PASS |

---

## Automated Verification Commands Executed

- `uv run pytest tests/evals/ -q` → `37 passed, 5 deselected`
- `uv run python scripts/evals/driver.py --offline --suite offline` → `[eval] suite=offline mode=offline passed=7/7` (exit `0`)
- `uv run pytest tests/evals/test_eval_live.py -m integration --collect-only -q` → `5 tests collected`
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q` → `2121 passed, 20 deselected`
- `uv run ruff check strands_code_cli tests scripts` → `All checks passed!`
- `uv run ruff format --check strands_code_cli tests scripts` → `160 files already formatted`
- `uv run xenon --max-absolute C strands_code_cli tests scripts` → exit `0`
- `uv run lint-imports` → `Contracts: 1 kept, 0 broken.`
- `uv lock --check` → exit `0`
- `git diff ee42ea2 -- strands_code_agent/` → empty
