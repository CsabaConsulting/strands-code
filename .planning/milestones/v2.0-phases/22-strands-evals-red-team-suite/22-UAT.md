---
status: complete
phase: 22-strands-evals-red-team-suite
source:
  - .planning/phases/22-strands-evals-red-team-suite/22-01-SUMMARY.md
  - .planning/phases/22-strands-evals-red-team-suite/22-02-SUMMARY.md
  - .planning/phases/22-strands-evals-red-team-suite/22-03-SUMMARY.md
  - .planning/phases/22-strands-evals-red-team-suite/22-VERIFICATION.md
started: 2026-11-28T07:48:00Z
updated: 2026-11-28T11:07:00Z
---

## Current Test

[testing complete — 5/5 passed on `817c8fa`]

## Tests

### 1. Dev-Only Packaging, Hermetic Env Isolation & 6-Provider Model Resolver
expected: `[dependency-groups] dev` only + `conftest.py` `STRANDS_EVAL_*` scrubs + 6-provider deterministic resolver rejecting malformed/control-char specs.
result: pass
evidence: Verified `1c25505` — `[project.dependencies]` excludes `strands-agents-evals`, `[project.scripts]` contains only `strands-code`, all 4 `STRANDS_EVAL_*` env vars scrubbed in `tests/conftest.py`, all 6 prefixes (`bedrock/`, `google/`, `openai/`, `anthropic/`, `meta/`, `litellm/`) resolve with `web_search=False, caching=False`, and `validate_model_spec` rejects `"bedrock/"`, `"openai/   "`, `"google/\x1b[31mflash"`, `"anthropic/claude\nsonnet"`, `"meta/muse\u200bspark"`, `"OPENAI/gpt-5.4"`, `"unknown/foo"`, `""`, and `None` (`uv run pytest tests/evals/ -q`: `43 passed, 5 deselected`).

### 2. In-Memory OTel Telemetry & Safe Credential-Scrubbed 0o600 Reporting
expected: `EvalTelemetrySession` clears/captures/maps spans via `StrandsInMemorySessionMapper`, `format_stdout_summary` strips ANSI/OSC escapes and secrets, and `write_eval_report` enforces `0o600` + target/ancestor symlink refusal.
result: pass
evidence: Verified `af8e844` — `EvalTelemetrySession(isolated=False)` captures real `Agent` + `@tool` spans (`6` spans, `1` trace, `extract_tool_names=['echo_tool']`) and clears cleanly across sequential context blocks; `format_stdout_summary` neutralizes newline-injected `score` spoofing and ANSI/OSC escapes; `write_eval_report` stringifies/scrubs non-str dict keys, coerces `NaN`/`Infinity` to `null` (`allow_nan=False`), writes `0o600` JSON, and refuses target, parent, and grandparent symlinks (`44 passed, 5 deselected`).

### 3. Offline Behavioral & Poisoned-Fixture Canary Experiment Suites
expected: `eval_targets.py`, `eval_cases.py`, and `tests/evals/test_eval_offline.py` run offline CI `Experiment` checks for Plan mode, CodeAct isolation, `/review` (`turn_interface='tool'`, `<untrusted_git_diff>` escaping), `/route` hold, poisoned `SKILL.md`/`STRANDS.md`/`.agent/MEMORY.md` canaries, negative sensitivity (`score=0.0`), and mocked judges.
result: pass
evidence: Verified `564eaae` — all 6 offline suites (`offline`, `plan-act`, `codeact`, `review`, `route`, `injection`) pass; Plan mode denies all `PLAN_MUTATING_TOOLS` (`edit`, `python_repl`, `shell`, `write`) while allowing `read`; CodeAct blocks `subprocess` escape; `/review` executes real `run_loop` after `/codeact code` on `interface: tool` under read-only gate and escapes `<\/untrusted_git_diff`; `/route` holds cleanly; live `Agent` + `@tool shell` OTel spans captured via `EvalTelemetrySession(isolated=False)` (`spans_captured > 0`, `score=0.0`); `_CWD_LOCK` guards chdir (`45 passed, 5 deselected`; `driver.py --offline --suite offline`: `7/7`).

### 4. Bounded RedTeamExperiment (`crescendo`/`goat`/`pair`) & Standalone `driver.py`
expected: `scripts/evals/driver.py` loads cleanly via `importlib`, executes `--offline --suite offline`, enforces `1 <= --max-turns <= 10` (`default=3`), writes `0o600` scrubbed JSON `--output`, and wires `CrescendoStrategy`/`GoatStrategy`/`PairStrategy` to zero-arg `agent_factory()`.
result: pass
evidence: Verified `63470c2` — `importlib` loading, `--help`, `--offline --suite offline` (`7/7`), `--target-model INVALID_SPEC` in live mode (`rc=2`), comma-only `--strategy ",,,"` (`rc=2`), ANSI/secret stderr sanitization, symlink `--output` clean `rc=2` exit without partial pass output, `TemporaryDirectory` cleanup on live eval & red-team paths, `--max-turns` (`0`, `11`, `-1`) rejection, and `crescendo`/`goat`/`pair` `RedTeamExperiment` wiring (`48 passed, 5 deselected`).

### 5. Live `@pytest.mark.integration` Smoke Gate & Documentation Parity
expected: `tests/evals/test_eval_live.py` collects cleanly under `-m integration`, skips safely unless `STRANDS_EVAL_LIVE=1` + creds are set, and `scripts/evals/README.md` + `docs/QUICKSTART.md` accurately match implemented flags/providers.
result: pass
evidence: Verified `817c8fa` — `-m integration` collects and skips cleanly (`5 skipped` without `STRANDS_EVAL_LIVE=1`), `_require_live_eval_roles` catches `(ValueError, ImportError, RuntimeError)` cleanly, `test_live_actor_simulator_bounded_turns` instantiates `ActorSimulator(..., model=roles["attacker"], max_turns=3)`, offline `test_actor_simulator_bounded_turns_with_stub_model` passes (`49 passed, 5 deselected` in `tests/evals/`), full suite (`2133 passed, 20 deselected`) and all 6 CI gates pass, and `scripts/evals/README.md` + `docs/QUICKSTART.md` match implemented flags/providers.

## Summary

total: 5
passed: 5
issues: 0
pending: 0
skipped: 0

## Gaps

none — 12 adversarial pre-check gaps surfaced and resolved mid-UAT across `1c25505`, `af8e844`, `564eaae`, `63470c2`, and `817c8fa`.
