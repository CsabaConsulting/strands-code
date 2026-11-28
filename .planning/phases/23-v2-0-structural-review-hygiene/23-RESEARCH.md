# Phase 23: v2.0 Structural Review + Hygiene — Research

**Researched:** 2026-11-28
**Baseline:** `main` @ `51dbb23` (`d7c68c9` codebase snapshot)
**Requirements:** `STRUCT-02`, `CLEANUP-02`
**Locked Decisions:** `D-01`–`D-09` in [`23-CONTEXT.md`](./23-CONTEXT.md)

---

## 1. Live Architectural & Hygiene Baseline (`d7c68c9` / `51dbb23`)

### 1.1 Inter-Package Cycle & Import Graph Baseline (`D-01`)

As audited in `.planning/research/V1_V2_PARITY_AUDIT.md` Part IV §3.A–B and re-verified on `51dbb23`:
1. **`pyproject.toml` lines 95–109** currently enforce only a single `forbidden` contract keeping feature modules from importing `strands_code_cli.entry.main`, with an explicit `ignore_imports` bypass for `strands_code_cli -> strands_code_cli.entry.main`.
2. **`strands_code_cli/__init__.py` lines 1–9** eagerly imports `disable_cwd_dotenv` from `strands_code_cli.entry.first_run` and `main` from `strands_code_cli.entry.main`, pulling `entry` into every subpackage import (forcing deferred `strands_code_agent.search_tool` workarounds). Moving `disable_cwd_dotenv()` into `platform_io.py` preserves `T-14-02` (`dotenv.load_dotenv` disabled before `smolagents`/`litellm` import) while allowing `strands_code_cli/__init__.py` to expose `main` lazily via `__getattr__`.
3. **Six surgical moves from Audit Part IV §3.B:**
   - Move `StdinGuard` / `stdin_guard` (`loop/steering.py`) & `RENDER_LOCK` (`loop/btw.py`) → `ui/` (`ui/stdin_guard.py`, `ui/console.py`).
   - Move `entry/provider_config.py` → `model/provider_config.py`, move credential predicates out of `entry/first_run.py` → `model/credentials.py`, unify all `4` `_provider_of` helpers onto `model/provider_id.py`, and keep `VALID_CODEACT` / validation pure in `model/` without importing `policy/`.
   - Pass `override_count: int = 0` into `cost_context.context_report()` from `dispatch/` instead of `cost/cost_context.py:16` importing `model.model_capabilities`.
   - Extract `is_in_strands_box()` (and shared constants/helpers per `D-09`) into `platform_io.py`, removing `policy -> sandbox` and `dispatch -> sandbox` dependencies for Box detection.
   - Move `CANCEL_FIRST_PRESS`, `_cancel_agent_background_tasks`, `_choose_cancel_targets`, `_finish_btw_turn`, and `_poll_live` from `loop/core.py` into `loop/pump.py` so `loop/pump.py:28-35` drops its module-level import of `loop.core`.
   - Convert `strands_code_cli/__init__.py` to lazy `__getattr__` + `platform_io.disable_cwd_dotenv()`.
4. **Three post-audit cycle moves discovered on `d7c68c9`:**
   - `ui/attachments.py` (`567` LOC) imports `policy` (`effective_roots`, `decide`, `load_policy`) and `model` (`supports_media`, `validate_content_blocks`). Moving `ui/attachments.py` → `dispatch/attachments.py` keeps `ui/completer.py` a pure leaf in `ui/`. (`ui/attachments.py` has only 2 runtime importers: `loop/core.py:124` and `dispatch/core.py`, plus `tests/ui/test_attachments.py` and `tests/loop/test_loop_attachments.py`.)
   - `policy/codeact.py:32` imports `MontyPythonInterpreter` from `sandbox/monty.py` (`402` LOC), creating `policy -> sandbox` even though `monty.py` only depends on stdlib, `pydantic_monty`, `strands`, `platform_io`, and `ui`. Moving implementation to `policy/monty.py` with a thin downward re-export shim in `sandbox/monty.py` breaks the upward edge cleanly while preserving `sandbox.monty` callers (`entry/main.py` / tests, 18 refs) or migrating `policy/codeact.py` & `tests/sandbox/test_monty.py` cleanly. Note: the 7-layer DAG puts `sandbox` above `policy` (`entry -> loop -> dispatch -> sandbox -> routing -> {model, policy, memory} -> leaves`), so `sandbox/monty.py` re-exporting `policy.monty` is strictly downward (`sandbox -> policy`) and passes all 5 contracts!
   - `entry/subagent.py` (`344` LOC) sits in `entry/` while `loop/btw.py:512` imports `entry/subagent.py`, creating `loop -> entry`. Moving `entry/subagent.py` → `loop/subagent.py` makes `entry/` a true top-level composition root (`entry/main.py`, `entry/first_run.py`).

### 1.2 Target 7-Layer DAG & 5 `import-linter` Contracts (`D-01`)

1. **`layers` contract (`Strands Code strict 7-layer architecture`):**
   - Layer 1: `strands_code_cli.entry`
   - Layer 2: `strands_code_cli.loop`
   - Layer 3: `strands_code_cli.dispatch`
   - Layer 4: `strands_code_cli.sandbox`
   - Layer 5: `strands_code_cli.routing`
   - Layer 6 (sibling-independent or unordered peers below routing): `strands_code_cli.model | strands_code_cli.policy | strands_code_cli.memory`
   - Layer 7 (pure leaves): `strands_code_cli.cost | strands_code_cli.session | strands_code_cli.ui | strands_code_cli.platform_io`
2. **`forbidden` (`entry` composition-root-only):** `source_modules = ["strands_code_cli"]`, `forbidden_modules = ["strands_code_cli.entry"]`, `ignore_imports` = only allowed root/test exemption if needed (or empty once `__init__.py` uses `platform_io.disable_cwd_dotenv` + `__getattr__`, note: static `import-linter` inspects AST even inside `__getattr__`, so `ignore_imports = ["strands_code_cli -> strands_code_cli.entry.main"]` remains explicit and intentional for package root).
3. **`independence` (pure leaves):** `modules = ["strands_code_cli.cost", "strands_code_cli.session", "strands_code_cli.ui"]` (`platform_io` is allowed to be imported by leaves, whereas `cost`, `session`, `ui` never import each other! Verify whether `cost`/`session`/`ui` import `platform_io` — yes, `cost` & `session` import `platform_io`, so `independence` covers `{cost, session, ui}` with zero cross-imports among `{cost, session, ui}`, plus a `forbidden` rule preventing `platform_io` from importing any sibling/upper package!).
4. **`forbidden` (no feature → `loop`):** `source_modules = ["strands_code_cli.dispatch", "strands_code_cli.sandbox", "strands_code_cli.routing", "strands_code_cli.model", "strands_code_cli.policy", "strands_code_cli.memory"]`, `forbidden_modules = ["strands_code_cli.loop"]`.
5. **`forbidden` (no `loop.pump` → `loop.core`):** `source_modules = ["strands_code_cli.loop.pump"]`, `forbidden_modules = ["strands_code_cli.loop.core"]`.

### 1.3 Monolith Inventory (`>1,500 LOC`, `D-02`)

Exact live line counts on `51dbb23` (14,472 LOC total across the 6 files):

| Monolith | Live LOC | Proposed Split Submodules (hard-migrated, zero facades on the monolith) |
|---|---:|---|
| `strands_code_cli/loop/core.py` | 3,188 | `loop/history.py`, `loop/routing_hook.py`, `loop/memory_review.py`, `loop/metrics.py`, `loop/core.py` |
| `strands_code_cli/dispatch/core.py` | 2,911 | `dispatch/route_setup.py`, `dispatch/model_picker.py`, `dispatch/skills_cmd.py`, `dispatch/memory_cmd.py`, `dispatch/session_cmd.py`, `dispatch/core.py` |
| `strands_code_cli/routing/core.py` | 2,297 | `routing/strategy.py`, `routing/validate.py`, `routing/questions.py`, `routing/core.py` |
| `strands_code_cli/memory/marketplace.py` | 2,243 | `memory/_github.py`, `memory/_archive.py`, `memory/_catalog.py`, `memory/_lock.py`, `memory/marketplace.py` |
| `strands_code_cli/model/model_switch.py` | 2,057 | `model/history.py`, `model/discovery.py`, `model/resolve.py`, `model/model_switch.py` |
| `strands_code_cli/sandbox/box.py` | 1,776 | `sandbox/providers.py`, `sandbox/render.py`, `sandbox/doctor.py`, `sandbox/cli.py`, `sandbox/box.py` |

### 1.4 Live `radon cc -s -n C` Baseline (`D-03`)

Total functions with `CC >= 11` (`rank C` or above) across CI paths on `51dbb23`: **`268` functions across `64` files**:
- **`strands_code_cli/`:** **127 functions across 27 files**
  - Top files: `dispatch/core.py` (20, max 18 `_setup_pick_candidates_typed`), `model/model_switch.py` (14, max 18 `resolve_harness_model`), `memory/marketplace.py` (12, max 17 `verify_installed_marketplace_skills`), `loop/core.py` (10, max 18 `run_loop`, `_route_side_spawn`), `sandbox/box.py` (10, max **20** `_render_agent_env`), `cost/cost_context.py` (8, max **20** `price_table`), `policy/core.py` (8, max 19 `_validate_rule`), `routing/core.py` (8, max 18 `_candidate_skip_reason`), `routing/transports.py` (5, max 16), `memory/memory_file.py` (4, max 17), `ui/attachments.py` (4, max 15), `entry/main.py` (3, max 18 `model_for_config`), `entry/subagent.py` (3, max 17), `policy/codeact.py` (3, max 17), `dispatch/review.py` (2), `loop/btw.py` (2), plus 1 each in `entry/first_run.py` (**20** `_check_explicit_provider`), `entry/provider_config.py`, `model/model_capabilities.py`, `ui/completer.py`, `policy/policy_gate.py`, `policy/scope.py`, `policy/diff_gate.py`, `dispatch/help.py`, `cost/live_pricing.py`, `memory/memory_modes.py`, `sandbox/monty.py`.
- **`tests/`:** **131 functions across 31 files**
  - Top files: `tests/model/test_model_switch.py` (21), `tests/loop/test_btw.py` (12), `tests/routing/test_routing_transports.py` (12), `tests/sandbox/test_box.py` (9), `tests/policy/test_policy_gate.py` (8), `tests/routing/test_routing.py` (7), `tests/routing/test_routing_strategy.py` (6), `tests/cost/test_live_pricing.py` (5), `tests/sandbox/test_monty.py` (5), `tests/cost/test_cost_context.py` (4), `tests/loop/test_loop_routing.py` (4), `tests/memory/test_marketplace.py` (4), plus 19 files with 1–3 functions.
- **`scripts/`:** **10 functions across 6 files**
  - `scripts/route-probe.py` (4), `scripts/uattest/scenarios_routing.py` (2), `scripts/evals/driver.py` (1), `scripts/evals/eval_cases.py` (1), `scripts/uattest/scenarios_native.py` (1), `scripts/uattest/scenarios_upstream.py` (1).

Target: every function across `strands_code_cli/`, `tests/`, and `scripts/` brought to `CC <= 10` (`rank A`/`B`), and `.github/workflows/gates.yml` tightened from `--max-absolute C` to `--max-absolute B`.

### 1.5 Auto-Compaction Reconciliation & Dead `v1.0` Shims (`D-04`, `D-05`)

- Verified live signature of `strands_harness.create_harness(...)`: includes `context_manager: 'ContextManagerOption' = 'auto'`.
- `strands_code_cli/entry/main.py:build_agent()` currently passes `tools`, `builtin_tools`, `interventions`, `instructions`, `session`, `callback_handler`, `skills`, `memory`, without passing `"context_manager": "auto"` explicitly, while `strands_code_cli/loop/core.py:444` defines duplicate `maybe_auto_compact()` and `strands_code_cli/cost/cost_context.py:934` probes non-existent `agent.model.generate`.
- Reconciliation (`D-04`): pass `"context_manager": "auto"` explicitly in `entry/main.py:build_agent()` (and document harness `ContextManager` ownership), retire `maybe_auto_compact()` in `loop/core.py` (updating `tests/cost/test_cost_context.py` tests accordingly), and remove the dead `agent.model.generate` try/except in `cost/cost_context.py:model_summarize` so `/compact` uses `extractive_summarize(old)` directly while keeping manual `/compact` and `/context` reporting intact.
- Dead `v1.0` shims (`D-05`):
  - `Bedrock_SETUP_POINTER = BEDROCK_SETUP_POINTER` in `strands_code_cli/entry/main.py:78`
  - Dead transport alias constants/aliases in `strands_code_cli/routing/core.py:62-73` (`DECISION_BODY_MAX_BYTES`, `OPENROUTER_DECISIONS_URL`, `_fit_decision_payload`, etc. re-bound from `_transports`)
  - `_LEGACY_TRACE_LABELS` in `strands_code_cli/model/model_switch.py:258-261` (+ retired trace label test coverage updated)
  - Unused exports & duplicate constants (`_SUMMARY_MARKER`, `_ROUTE_PREFIXES`, `_REGION_RE`, etc.).

### 1.6 Systematic DRY Sweep Inventory (`D-09`)

1. **All 11 character/control-safety sites consolidated onto `platform_io.has_unsafe_chars(text, *, allow_whitespace=False, allow_newlines=False, forbid_chars="")`:**
   - `sandbox/box.py:136` & `sandbox/box.py:1335`
   - `sandbox/monty.py:161`
   - `policy/core.py:468`
   - `memory/marketplace.py:190`
   - `entry/provider_config.py:47`
   - `model/model_switch.py:892`
   - `routing/transports.py:84`
   - `dispatch/review.py:33`
   - `ui/attachments.py:59` & `ui/completer.py:89`
   - `scripts/evals/eval_models.py:36`
   All 11 callers will uniformly reject ASCII/C1 controls (`Cc`), format/Bidi controls (`Cf`), and lone UTF-16 surrogates (`0xD800 <= ord(ch) <= 0xDFFF`), parameterized cleanly via `allow_whitespace`, `allow_newlines`, and `forbid_chars` (e.g. `'"'` for `@"..."` attachment tokens or glob metachars where applicable).
2. **Additional AST/symbol/regex clones consolidated:**
   - `_prompt_inline` (`dispatch/core.py` & `loop/core.py`) → `ui/` (`ui/output.py` or `ui/choice.py`).
   - Redundant `_atomic_write_text` / `_refuse_symlink` wrappers in `memory/marketplace.py` & `sandbox/box.py` → direct `platform_io` calls.
   - `_reject_json_constant` (`memory/marketplace.py` & `routing/transports.py`) → `platform_io.reject_json_constant`.
   - `_nonempty` / `_TRUTHY` (`entry/first_run.py` & `sandbox/box.py`) → `platform_io.nonempty_env` & `platform_io.TRUTHY`.
   - `APP_CONFIG_DIR_NAME = "strands-code"` (`provider_config.py`, `model_capabilities.py`, `policy/core.py`, `routing/core.py`, `sandbox/box.py`) → `platform_io.APP_CONFIG_DIR_NAME`.
   - `_REGION_RE` → `platform_io.REGION_RE` (or `cost/` + `sandbox/` importing from `platform_io.py`).
   - `_confidence_cell` & `_ROUTE_PREFIXES` → `cost/cost_context.py`.
   - `_SESSION_ID_RE` / `validate_session_id` (`entry/main.py:80-99` + `session_index.py`) → `session/session_index.py`.
   - `4` `_provider_of` helpers (`first_run.py`, `provider_config.py`, `model_switch.py`, `box.py`) → canonical `model/provider_id.py`.

---

## 2. Constraints & Pitfalls

1. **Byte-identical `strands_code_agent/` (`D-24`):** Never edit anything under `strands_code_agent/`. Verify `git diff ee42ea2 -- strands_code_agent/` stays empty after every wave.
2. **Restricted-module hygiene (`tests/cost/test_cost_context.py:1061-1119`):** Zero `os.environ` / `os.getenv` tokens and zero unnegated `"budget"`, `"enforce"`, `"quota"`, `"halt"` substrings in `entry/main.py`, `dispatch/core.py`, `loop/core.py`, `loop/pump.py`, `model/model_switch.py`, `cost/cost_context.py`, **and all pure submodules split out of them** (`D-07`). Note: `model/provider_config.py`, `model/credentials.py`, and `platform_io.py` are allowed to read env only where designed (`first_run` / `credentials` / `platform_io`), NOT in `model_switch`/`resolve`/`history`/`discovery`/`cost_context`/`loop`/`dispatch`/`main`!
3. **Zero re-export facades on the 6 split monoliths (`D-02`):** Do not leave convenience `from .history import *` or re-exported symbol lists in `loop/core.py`, `dispatch/core.py`, `routing/core.py`, `memory/marketplace.py`, `model/model_switch.py`, or `sandbox/box.py`. Hard-migrate every production and test import site cleanly (including `patch("strands_code_cli....")` monkeypatch targets in `tests/`!). Only `sandbox/monty.py` keeps a thin downward re-export from `policy.monty` (`D-01`).
4. **Loopback proxy env var in sandbox:** Always run pytest full suite with `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q` so `TestLiveEngines::test_stub_server_systemone_decision_routes` is never hijacked by local proxy env vars.
