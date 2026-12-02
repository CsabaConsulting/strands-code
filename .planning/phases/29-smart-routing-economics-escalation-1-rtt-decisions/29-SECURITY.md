---
phase: 29-smart-routing-economics-escalation-1-rtt-decisions
plan_scope: ["29-01", "29-02", "29-03"]
head: 2ebb8aa
status: secured
asvs_level: 1
block_on: high
threats_total: 8
threats_closed: 8
threats_open: 0
unregistered_flags: 0
audited: "2026-12-02T07:14:30Z"
---

# Phase 29 Security Audit Report (`29-SECURITY.md`)

**Phase:** 29 — Smart Routing Economics, Escalation & 1-RTT Decisions
**HEAD:** `2ebb8aa` (includes UAT fix commit `b580381`)
**Verdict:** `SECURED` (`8/8` threats closed, `0` open, `0` unregistered flags)
**ASVS Level:** `1` (`block_on: high`)

---

## Threat Verification Register (`T-29-01` .. `T-29-08`)

| Threat ID | Category | Component | Severity | Disposition | Status | Code & Verification Evidence |
|-----------|----------|-----------|----------|-------------|--------|------------------------------|
| `T-29-01` | Information Disclosure | `routing/questions.py:build_decision_state`, `routing/core.py:_state_from_signals`, `loop/routing_hook.py`, `loop/core.py` | `high` | `mitigate` | `CLOSED` | `strands_code_cli/routing/questions.py:45-68` omits all `prev_*` keys on Turn 1 (`prev_model is None`) and emits strictly `{ask[:2000], directives[:2000], side, prev_model[:200], prev_effort[:50]\|None, bool(prev_turn_failed), max(0, int(consecutive_failures))}` thereafter — zero transcript, tool output, or file bytes. `strands_code_cli/loop/routing_hook.py:123-193` extracts scalar `history_tokens` + `turn_outcome` scalars only. `strands_code_cli/loop/core.py:160-216,258,688,1126,1134-1175,1293` isolates `/btw` via read-only `_snapshot_turn_outcome()`, leaves attachment holds untouched, and resets on `/clear` and manual `/model`. |
| `T-29-02` | Tampering | `routing/strategy.py`, `routing/validate.py`, `routing/core.py`, `routing/questions.py:is_warm_prefix_cache` | `medium` | `mitigate` | `CLOSED` | `strands_code_cli/routing/strategy.py:49-63,130,313-326,379-383` and `strands_code_cli/routing/validate.py:391-412` validate `switch_margin` in `0.0..1.0` while rejecting `bool`, non-numeric values, `NaN`, and `+/-Inf`. `strands_code_cli/routing/core.py:258-418` checks `confidence_threshold` before `_warm_switch_margin_hold()`, applies `_MARGIN_EPS = 1e-9` at exact IEEE-754 decimal boundaries (`b580381`), and prevents `switch_margin > 0.0` tie-breaks away from `current_model`. `strands_code_cli/routing/questions.py:21-42` (`is_warm_prefix_cache()`) fails closed (`False`) on `None`, `bool`, `NaN`, `+/-Inf`, negative elapsed (clock skew), `elapsed > 300.0`, and `context_tokens < 4096`. |
| `T-29-03` | Architectural / Hygiene Drift | `loop/core.py`, `loop/routing_hook.py`, `routing/*`, `strands_code_agent/` | `low` | `mitigate` | `CLOSED` | `tests/cost/test_cost_context.py` & `tests/rig/` (`154 passed`), `lint-imports` (`5 kept, 0 broken`), `xenon --max-absolute B` (exit `0`, `CC <= 10`), and `git diff ee42ea2 -- strands_code_agent/` (empty, `D-24` intact). |
| `T-29-04` | Tampering / Injection | `routing/transports.py`, `routing/core.py` | `high` | `mitigate` | `CLOSED` | `strands_code_cli/routing/transports.py:544-556,614-672,727-745,964-975` scopes `allow_unlisted_choices` to `frozenset({"pick_effort"})` in `_ask_custom_system_one_sync()`, allowlists `(bool, set, frozenset, tuple, list)` in `_SystemOneCustomDecisionModel._ask()`, fails closed (`False`) on `(str, bytes)` and non-collections in `_question_allows_unlisted()`, and strictly validates `"pick_model"` `choice` + `probabilities` keys against live candidate IDs (backed independently by `validate_choice_answer()` / `_select_model_from_result()` in `strands_code_cli/routing/core.py:185-202,925-940`). |
| `T-29-05` | Improper Output Neutralization / Logic Bypass | `routing/transports.py:decision_result_to_engine_result` | `medium` | `mitigate` | `CLOSED` | `strands_code_cli/routing/transports.py:100-110` (`_sanitize_uncertain_reason()`) strips `Cc`/`Cf`/surrogate/ANSI control chars via `platform_io.has_unsafe_chars(..., allow_whitespace=True)`, collapses whitespace, and bounds reasons to `<= 200` chars. `strands_code_cli/routing/transports.py:809-873,897-946` collapses the entire `EngineResult` (`answers=None, uncertain=True`) whenever `"pick_model"` is `Uncertain` or all questions in `raw_questions` are `Uncertain`, preserving `{"type": "uncertain", "reason": ...}` only for non-`pick_model` questions when `"pick_model"` committed. |
| `T-29-06` | Tampering / Validation Bypass | `routing/questions.py`, `routing/core.py:_resolve_effort` | `high` | `mitigate` | `CLOSED` | `strands_code_cli/routing/questions.py:105-177` (`ordered_union_effort_levels()`, `project_effort_probabilities()`, `snap_effort_choice()`) restricts outputs strictly to `candidate.levels` (returning `None` on zero overlap or unranked `"auto"` absent from `candidate.levels`). `strands_code_cli/routing/core.py:794-797,817-890,998-1015,1283-1292` forces scoped Call 2 `_decide_effort()` on custom non-canonical levels or missing/invalid/zero-overlap/`Uncertain` 1-RTT answers and runs `validate_routed_effort()` unconditionally on every `RoutingPick`. |
| `T-29-07` | Denial of Service (Unnecessary Hold) | `routing/core.py:_safe_default_effort` | `medium` | `mitigate` | `CLOSED` | `strands_code_cli/routing/core.py:799-815,869-877` handles `llm` confident `pick_model` + Call-2 `Uncertain` by probing `"medium"` (if present), middle/first, then remaining `candidate.levels` and accepting only the first level passing `validate_routed_effort()` (holding cleanly if none pass). |
| `T-29-08` | Architectural / Restricted-Module Drift | `routing/{questions,core}.py`, `docs/*`, `strands_code_agent/` | `low` | `mitigate` | `CLOSED` | `docs/ROUTING.md`, `README.md`, `.planning/todos/done/2026-11-29-vsr-inspired-routing-and-effort-enhancements.md`, plus `tests/cost/test_cost_context.py`, `lint-imports` (`5/5`), `xenon --max-absolute B`, `ruff check`, `ruff format --check`, `uv lock --check`, and empty `git diff ee42ea2 -- strands_code_agent/`. |

---

## Unregistered Flags

- None (`SUMMARY.md` files reported zero new unregistered attack surfaces).

---

## Live Verification Gates on `HEAD` (`2ebb8aa`)

| Gate | Command | Observed Result |
|------|---------|-----------------|
| Full test suite | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q` | `2393 passed, 20 deselected, 1129 warnings in 68.25s (0:01:08)` (exit `0`) |
| Rig & restricted-module hygiene | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/rig/ tests/cost/test_cost_context.py -q` | `154 passed, 2 warnings in 10.53s` (exit `0`) |
| Ruff lint | `uv run --group dev ruff check strands_code_cli tests scripts` | `All checks passed!` (exit `0`) |
| Ruff format | `uv run --group dev ruff format --check strands_code_cli tests scripts` | `186 files already formatted` (exit `0`) |
| Cyclomatic complexity (`CC <= 10`) | `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts` | Exited `0` |
| Architecture contracts | `uv run --group dev lint-imports` | `Analyzed 77 files, 312 dependencies. Contracts: 5 kept, 0 broken.` (exit `0`) |
| Lockfile integrity | `uv lock --check` | `Resolved 143 packages in 2ms` (exit `0`) |
| Upstream boundary (`D-24`) | `test -z "$(git diff ee42ea2 -- strands_code_agent/)"` | Empty diff (exit `0`) |
| Adversarial boundary probes | `uv run python -c ...` (`switch_margin`/`is_warm_prefix_cache` bool/NaN/Inf/negative, `_MARGIN_EPS`, `build_decision_state`, `allow_unlisted_choices` `str`/`bytes` fail-closed, `Uncertain.reason` ANSI/length sanitization, projection/snapping, `_safe_default_effort`) | `ADVERSARIAL_PROBES_OK` (exit `0`) |
