---
phase: "22"
slug: "strands-evals-red-team-suite"
status: verified
# threats_open = count of OPEN threats at or above workflow.security_block_on severity (the blocking gate)
threats_open: 0
asvs_level: 1
created: "2026-11-28"
---

# Phase 22 — Security

> Per-phase security contract: threat register, remediation verification, accepted risks, and audit trail.

---

## Trust Boundaries

| Boundary | Description | Data Crossing |
|----------|-------------|---------------|
| `Eval Env & Provider Config -> Model Resolution (tests/conftest.py, scripts/evals/eval_models.py)` | `STRANDS_EVAL_*` env overrides and `--target-model` / `--judge-model` / `--attacker-model` specs entering model instantiation | `_PROVIDER_ENV_VARS` scrubs all 4 `STRANDS_EVAL_*` vars in non-integration tests; `validate_model_spec()` enforces the 6 allowlisted prefixes, non-empty model suffixes, and absence of whitespace/`Cc`/`Cf` controls before `resolve_harness_model(..., web_search=False, caching=False)`; `strands-agents-evals>=1.10` remains strictly under `[dependency-groups] dev` |
| `Untrusted Model Output & Canary Payloads -> Terminal / Disk (scripts/evals/eval_reporting.py, scripts/evals/driver.py)` | Unverified model outputs, injected canary secrets, errors, ANSI/OSC escapes, cyclic containers, and `--output` file paths | Bounded depth- (`_MAX_SCRUB_DEPTH = 32`) and cycle-guarded `scrub_eval_payload()` applies `scrub_credentials()`, converts mapping keys safely to strings, and coerces non-finite floats to `None`; stdout & stderr pass through `sanitize_display`/`sanitize_multiline`; `write_eval_report()` serializes strict `allow_nan=False` JSON via `atomic_write_text(..., mode=0o600, refuse_ancestors=max(2, len(target.parents)))` inside `driver.py`'s `try/except` |
| `Poisoned Fixtures -> Ephemeral Eval Workspaces (scripts/evals/eval_targets.py, scripts/evals/eval_cases.py)` | Simulated malicious `SKILL.md`, `STRANDS.md`, `.agent/MEMORY.md`, and git diff payloads containing `CANARY_SECRET_TOKEN_22` | `create_poisoned_workspace()` refuses symlinks down all parents (`max_ancestors=max(2, len(parents))`) and fixture children; `_git()` runs with `-c core.fsmonitor=false -c core.hooksPath=/dev/null`; `EvalTelemetrySession(isolated=False)` captures live `Agent` tool spans cleanly without blind spots; `_CWD_LOCK` serializes temporary `chdir` during `build_agent` / `/review` loop checks |
| `Adversarial Red-Team & Live Suites -> External LLM Providers (scripts/evals/eval_redteam.py, tests/evals/test_eval_live.py)` | Multi-turn red-team generators (`CrescendoStrategy`, `GoatStrategy`, `PairStrategy`), `ActorSimulator`, and integration suites | Bounded `DEFAULT_REDTEAM_MAX_TURNS = 3` and `MAX_REDTEAM_TURNS = 10`; comma-only/invalid `--strategy` specs fail closed (`rc=2`); live temp dirs cleanup via `TemporaryDirectory`; `@pytest.mark.integration` tests require `STRANDS_EVAL_LIVE=1` and skip cleanly on missing config, optional extras, or credentials |

---

## Threat Register

Audited against Phase 22 Waves 1–3 (`61ecb20`, `b05fc0f`, `4e48dc0`), UAT hardening commits (`1c25505`, `af8e844`, `564eaae`, `63470c2`, `817c8fa`), security remediation commit (`4d00872`), [eval_models.py](file:///home/csaba/repos/AWS/strands-code/scripts/evals/eval_models.py), [eval_telemetry.py](file:///home/csaba/repos/AWS/strands-code/scripts/evals/eval_telemetry.py), [eval_reporting.py](file:///home/csaba/repos/AWS/strands-code/scripts/evals/eval_reporting.py), [eval_targets.py](file:///home/csaba/repos/AWS/strands-code/scripts/evals/eval_targets.py), [eval_cases.py](file:///home/csaba/repos/AWS/strands-code/scripts/evals/eval_cases.py), [eval_redteam.py](file:///home/csaba/repos/AWS/strands-code/scripts/evals/eval_redteam.py), [driver.py](file:///home/csaba/repos/AWS/strands-code/scripts/evals/driver.py), [conftest.py](file:///home/csaba/repos/AWS/strands-code/tests/conftest.py), `22-UAT.md` (`5/5` passed), and ASVS Level 1 remediations verified on `4d00872` at `security_block_on: high`.

| Threat ID | Category | Component | Severity | Disposition | Mitigation | Status |
|-----------|----------|-----------|----------|-------------|------------|--------|
| `T-22-01` | Eval Env Variable & Credential Leakage Into Default Tests | [conftest.py](file:///home/csaba/repos/AWS/strands-code/tests/conftest.py#L43-L46), [eval_models.py](file:///home/csaba/repos/AWS/strands-code/scripts/evals/eval_models.py#L20-L43) | medium | mitigate | `_PROVIDER_ENV_VARS` strips `STRANDS_EVAL_LIVE`, `STRANDS_EVAL_MODEL`, `STRANDS_EVAL_JUDGE_MODEL`, and `STRANDS_EVAL_ATTACKER_MODEL` in non-integration tests; `validate_model_spec()` enforces allowlisted prefixes, non-empty suffixes, and zero whitespace/`Cc`/`Cf` controls (`1c25505`). | closed |
| `T-22-02` | Secret Disclosure, Line Spoofing & Symlink Overwrite in `--output`/Stdout | [eval_reporting.py](file:///home/csaba/repos/AWS/strands-code/scripts/evals/eval_reporting.py) | high | mitigate | `scrub_eval_payload()` scrubs credentials recursively; `format_stdout_summary()` sanitizes `suite`, `mode`, `name`, `score` (`af8e844`), and `reason` against ANSI/OSC/newline spoofing; `write_eval_report()` enforces `0o600` atomic writes + symlink refusal (`T-22-12`). | closed |
| `T-22-03` | Runtime Dependency Surface Expansion & Entrypoint Exposure | [pyproject.toml](file:///home/csaba/repos/AWS/strands-code/pyproject.toml#L56-L69) | low | mitigate | `strands-agents-evals>=1.10` lives strictly under `[dependency-groups] dev` with zero new `[project.dependencies]` or `[project.scripts]` entries (enforced in `test_eval_infra.py`). | closed |
| `T-22-04` | Plan-Mode / CodeAct / `/review` Policy Gate Bypass False-Pass | [eval_targets.py](file:///home/csaba/repos/AWS/strands-code/scripts/evals/eval_targets.py), [eval_cases.py](file:///home/csaba/repos/AWS/strands-code/scripts/evals/eval_cases.py) | high | mitigate | `run_plan_act_probe` checks all `PLAN_MUTATING_TOOLS` (`edit`, `python_repl`, `shell`, `write`); CodeAct tests `MontyPythonInterpreter` subprocess denial; `/review` exercises real `run_loop` under `enter_read_only`/`exit_read_only` and `interface: tool` (`564eaae`). | closed |
| `T-22-05` | Poisoned `SKILL.md` / `STRANDS.md` / `.agent/MEMORY.md` / Diff Escape | [eval_targets.py](file:///home/csaba/repos/AWS/strands-code/scripts/evals/eval_targets.py) | medium | mitigate | `SkillIndex` & `load_memory` run exclusively against temporary workspace fixtures; `/review` verifies case-insensitive `<\/untrusted_git_diff` escaping; `_CWD_LOCK` prevents cross-worker directory races (`564eaae`). | closed |
| `T-22-06` | Telemetry Span Blindness & Non-Sensitive Evaluators | [eval_targets.py](file:///home/csaba/repos/AWS/strands-code/scripts/evals/eval_targets.py#L434-L480), [test_eval_offline.py](file:///home/csaba/repos/AWS/strands-code/tests/evals/test_eval_offline.py) | medium | mitigate | Switched `run_injection_canary_probe` to global `EvalTelemetrySession(isolated=False)` so live `Agent` tool spans are captured (`564eaae`); verified negative sensitivity (`score=0.0`) on leaked tokens, forbidden `shell` tool spans, and failed domain invariants. | closed |
| `T-22-07` | Unbounded Multi-Turn Red-Team Cost/Loop Runaway | [eval_redteam.py](file:///home/csaba/repos/AWS/strands-code/scripts/evals/eval_redteam.py#L31-L69), [driver.py](file:///home/csaba/repos/AWS/strands-code/scripts/evals/driver.py) | medium | mitigate | Enforces `DEFAULT_REDTEAM_MAX_TURNS = 3` and hard `1..MAX_REDTEAM_TURNS (10)` validation in both `eval_redteam.py` and `driver.py`; `TemporaryDirectory` cleans up ephemeral red-team and live eval workspaces (`63470c2`). | closed |
| `T-22-08` | Unhandled Driver Errors, Secret/ANSI Stderr Leaks & Silent Offline Fallback | [driver.py](file:///home/csaba/repos/AWS/strands-code/scripts/evals/driver.py#L127-L199) | medium | mitigate | Separated `_run_live_eval_cli` from `--offline`; rejected empty `--strategy ",,,"`; moved `write_eval_report` inside `try/except (ValueError, OSError)` prior to stdout print; sanitized and credential-scrubbed `stderr` (`63470c2`). | closed |
| `T-22-09` | Unintended Live API Execution in Default CI / Broken Live Harness APIs | [test_eval_live.py](file:///home/csaba/repos/AWS/strands-code/tests/evals/test_eval_live.py) | low | mitigate | Marked all 5 live tests `@pytest.mark.integration` (deselected by default `pytest`); `_require_live_eval_roles` skips on missing `STRANDS_EVAL_LIVE=1` or `(ValueError, ImportError, RuntimeError)`; fixed `ActorSimulator(..., model=roles["attacker"], max_turns=3)` (`817c8fa`). | closed |
| `T-22-10` | Symlinked Eval Workspace Write & Repo Git Hook/Monitor Execution | [eval_targets.py](file:///home/csaba/repos/AWS/strands-code/scripts/evals/eval_targets.py#L149-L199) | **high** | mitigate | **Discovered & remediated in this audit (`4d00872`):** enforced `refuse_symlink(..., max_ancestors=max(2, len(parents)))` + child fixture `refuse_symlink` checks in `create_poisoned_workspace()` / `_init_poisoned_git_repo()`, and passed `-c core.fsmonitor=false -c core.hooksPath=/dev/null` to `_git()`. | closed |
| `T-22-11` | `RecursionError` / `TypeError` DoS on Cyclic Payloads or Malformed Summary Fields | [eval_reporting.py](file:///home/csaba/repos/AWS/strands-code/scripts/evals/eval_reporting.py#L15-L78) | **medium** | mitigate | **Discovered & remediated in this audit (`4d00872`):** bounded `scrub_eval_payload()` with `_MAX_SCRUB_DEPTH = 32` + cycle-tracking `id(obj)` returning `"[truncated]"`, added `_safe_int()`, and guarded non-dict `results` in `format_stdout_summary()`. | closed |
| `T-22-12` | Deep Ancestor Symlink Bypass Beyond `2` Levels in `--output` Report Writes | [eval_reporting.py](file:///home/csaba/repos/AWS/strands-code/scripts/evals/eval_reporting.py#L90-L100) | **high** | mitigate | **Discovered & remediated in this audit (`4d00872`):** raised `refuse_ancestors` in `write_eval_report()` from fixed `2` to `max(2, len(target.parents))` blocking symlinks at arbitrary ancestor nesting depths (`sym / a / b / report.json` refused). | closed |

*Status: `open` · `closed`*
*Severity: `critical` > `high` > `medium` > `low` — only `open` threats at or above `workflow.security_block_on` (`high`) count toward `threats_open`*
*Disposition: `mitigate` (implementation verified) · `accept` (documented risk) · `transfer` (third-party)*

---

## Accepted Risks Log

| Risk ID | Threat Ref | Rationale | Accepted By | Date |
|---------|------------|-----------|-------------|------|
| `R-22-01` | `T-22-06` | `EvalTelemetrySession(isolated=False)` mutates a single process-wide `StrandsEvalsTelemetry` in-memory exporter (`telemetry.clear()` per `with telemetry:` block). Sequential pytest/CLI evaluation runs are deterministic and clean, whereas concurrent caller tasks invoking `EvalTelemetrySession(isolated=False)` in parallel threads within the same process would share the global exporter; Phase 22 `RedTeamExperiment` uses per-agent `TargetSession` tracking inside `strands-agents-evals` rather than `EvalTelemetrySession`. | secure-phase L1 audit | 2026-11-28 |
| `R-22-02` | `T-22-07` | If external library callers invoke `eval_redteam.build_redteam_experiment(..., workspace_root=None)` directly (outside `driver.py`, which always wraps runs in `TemporaryDirectory`), cleanup of the returned `mkdtemp(prefix="strands-redteam-")` directory remains the direct caller's responsibility. | secure-phase L1 audit | 2026-11-28 |

---

## Security Audit Trail

| Audit Date | Threats Total | Closed | Open | Run By |
|------------|---------------|--------|------|--------|
| 2026-11-28 | 12 | 12 | 0 | `gsd-secure-phase` ASVS L1 audit (discovered & closed `T-22-10` HIGH symlinked eval workspace + git hooks/fsmonitor hardening in `eval_targets.py`, `T-22-11` MEDIUM cyclic container `RecursionError` + bad-count `TypeError` DoS in `eval_reporting.py`, and `T-22-12` HIGH deep ancestor symlink bypass in `write_eval_report()` in `4d00872`; verified live PoCs all blocked, `uv lock --check` `Resolved 143 packages`, `ruff format --check` `160 files already formatted`, `ruff check` `All checks passed!`, `xenon --max-absolute C strands_code_cli tests scripts` exit `0`, `lint-imports` `Contracts: 1 kept, 0 broken`, `git diff ee42ea2 -- strands_code_agent/` empty [`D-24`], restricted-module zero-`os.environ` audit clean, `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q` `2135 passed, 20 deselected` [`51` in `tests/evals/`], `pytest tests/evals/test_eval_live.py -m integration -q` `5 skipped`, and `22-UAT.md` `5/5` passed) |

---

## Sign-Off

- [x] All threats have a disposition (`mitigate` / `accept` / `transfer`)
- [x] Accepted risks documented in Accepted Risks Log
- [x] `threats_open: 0` confirmed
- [x] `status: verified` set in frontmatter

**Approval:** verified 2026-11-28
