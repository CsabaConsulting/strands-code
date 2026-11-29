# Phase 23: v2.0 Structural Review + Hygiene — Patterns & Architecture Spec

**Created:** 2026-11-28
**Purpose:** Canonical module ownership, 7-layer DAG boundary rules, DRY helper signatures, monolith split targets, and `CC <= 10` refactoring patterns for Waves 1–6.

---

## 1. Strict 7-Layer DAG & `import-linter` Enforcement (`D-01`)

```text
Layer 1:  entry          (composition root: main, first_run)
            │
Layer 2:  loop           (turn loop, pump, btw, steering, subagent, history, routing_hook, memory_review, metrics)
            │
Layer 3:  dispatch       (slash dispatcher, route_setup, model_picker, skills_cmd, memory_cmd, session_cmd, review, help, attachments)
            │
Layer 4:  sandbox        (box host CLI/config/render/doctor/providers + thin monty re-export)
            │
Layer 5:  routing        (decision routing core, strategy, validate, questions, transports)
            │
Layer 6:  model | policy | memory   (peers; zero imports of loop/dispatch/sandbox/routing)
            │
Layer 7:  cost | session | ui | platform_io   (pure leaves; zero upward imports; cost/session/ui independent of each other)
```

### Canonical 5 Contracts in `pyproject.toml` `[tool.importlinter]`

1. **Contract 1 (`layers`):** Strict 7-layer hierarchy `entry` → `loop` → `dispatch` → `sandbox` → `routing` → `model | policy | memory` → `cost | session | ui | platform_io`.
2. **Contract 2 (`forbidden`):** `source_modules = ["strands_code_cli"]`, `forbidden_modules = ["strands_code_cli.entry"]`, `ignore_imports = ["strands_code_cli -> strands_code_cli.entry.main"]`.
3. **Contract 3 (`independence` + leaf guard):**
   - `independence`: `modules = ["strands_code_cli.cost", "strands_code_cli.session", "strands_code_cli.ui"]` (zero cross-imports among leaves).
   - `platform_io` purity: `strands_code_cli.platform_io` imports zero `strands_code_cli.*` subpackages (verified by layer ordering — `platform_io` sits below all peers, or explicit layer tier below `cost | session | ui` if needed; keeping `cost | session | ui` in Layer 7 and `platform_io` in Layer 8 OR keeping 7 layers where Layer 7 uses `independent_modules` vs `platform_io` — **verified detail**: in `import-linter` `layers` contract, pipe syntax `a | b | c` allows siblings unless `exhaustive`, OR placing `strands_code_cli.platform_io` as sub-layer inside the Layer-7 DAG tier or Contract 3 ensures `cost`, `session`, `ui` can import `platform_io` while `cost`/`session`/`ui` are `independence`-enforced!). Specifically: if `layers` has `platform_io` below `cost | session | ui`, that counts as 8 containers or 7 logical tiers (`entry`, `loop`, `dispatch`, `sandbox`, `routing`, `{model, policy, memory}`, `{cost, session, ui}`, plus shared stdlib leaf `platform_io`!). Even better: in `import-linter`, `containers = ["strands_code_cli.entry", "strands_code_cli.loop", "strands_code_cli.dispatch", "strands_code_cli.sandbox", "strands_code_cli.routing", "strands_code_cli.model | strands_code_cli.policy | strands_code_cli.memory", "strands_code_cli.cost | strands_code_cli.session | strands_code_cli.ui", "strands_code_cli.platform_io"]` guarantees `platform_io` cannot import `cost`, `session`, `ui`, or anything above it, while `cost`, `session`, `ui` can import `platform_io` AND Contract 3 (`independence`) guarantees `{cost, session, ui}` cannot import one another! Verify cleanly with `uv run --group dev lint-imports`.

---

## 2. Canonical DRY Helpers (`D-09`)

### 2.1 `strands_code_cli/platform_io.py`

```python
APP_CONFIG_DIR_NAME = "strands-code"
TRUTHY = frozenset({"1", "true", "yes"})
REGION_RE = re.compile(r"^[a-z]{2}(-[a-z0-9]+)+-\d+$")

def has_unsafe_chars(
    text: str,
    *,
    allow_whitespace: bool = False,
    allow_newlines: bool = False,
    forbid_chars: str = "",
) -> bool:
    """Return True when text contains unsafe Cc/Cf controls, surrogates, or forbidden chars.

    - Always rejects C0/C1/DEL control chars (unicodedata.category(ch) == 'Cc'),
      format/Bidi/zero-width chars (unicodedata.category(ch) == 'Cf'),
      and UTF-16 surrogates (0xD800 <= ord(ch) <= 0xDFFF).
    - When allow_whitespace is True, allows ASCII space (' ') and tab ('\\t') unless allow_newlines is False for CR/LF.
    - When allow_newlines is True, allows '\\n' and '\\r' even inside Cc.
    - When allow_whitespace is False, rejects ch.isspace() (all Unicode/ASCII whitespace).
    - Always rejects any ch in forbid_chars.
    """

def reject_json_constant(value: str) -> typing.NoReturn:
    """Reject NaN/Infinity/-Infinity tokens in strict json.loads(..., parse_constant=...)."""
    raise ValueError(f"Non-standard JSON constant {value!r} is not allowed")

def nonempty_env(name: str, env: Mapping[str, str] | None = None) -> bool: ...
def is_in_strands_box(env: Mapping[str, str] | None = None) -> bool: ...
def disable_cwd_dotenv() -> None: ...
```

### 2.2 Leaf Modules Unifying Clones

| Symbol / Role | Canonical Home | Retires Duplicate Copies In |
|---|---|---|
| `StdinGuard`, `stdin_guard` | `strands_code_cli/ui/stdin_guard.py` | `loop/steering.py` |
| `RENDER_LOCK` | `strands_code_cli/ui/console.py` | `loop/btw.py` |
| `prompt_inline` | `strands_code_cli/ui/output.py` (or `ui/choice.py`) | `dispatch/core.py:749`, `loop/core.py:135` |
| `SESSION_ID_RE`, `MAX_SESSION_ID_LEN`, `validate_session_id` | `strands_code_cli/session/session_index.py` | `entry/main.py:80-99`, `session_index.py` |
| `confidence_cell`, `ROUTE_PREFIXES`, `SUMMARY_MARKER` | `strands_code_cli/cost/cost_context.py` | local redefinitions across `dispatch/`, `routing/` |
| `ProviderConfig`, `_validate_base_url`, `load/save_provider_config` | `strands_code_cli/model/provider_config.py` | `entry/provider_config.py` |
| `provider_has_credentials`, `check_*_credentials`, ambient defaults | `strands_code_cli/model/credentials.py` | `entry/first_run.py` |
| `provider_of(model_ref, *, preserve_litellm_vendor=False)` (unified signature) | `strands_code_cli/model/provider_id.py` | `first_run.py`, `provider_config.py`, `model_switch.py`, `sandbox/box.py` |
| `MontyPythonInterpreter` & host VM helpers | `strands_code_cli/policy/monty.py` (+ thin downward re-export in `sandbox/monty.py`) | `policy/codeact.py` upward import removed |
| `@file` attachment collection & media guard | `strands_code_cli/dispatch/attachments.py` | `ui/attachments.py` |
| `build_cli_subagent` | `strands_code_cli/loop/subagent.py` | `entry/subagent.py` |
| `_atomic_write_text` / `_refuse_symlink` wrappers | Direct `platform_io.atomic_write_text` / `platform_io.refuse_symlink` | `memory/marketplace.py`, `sandbox/box.py` wrappers |

---

## 3. Monolith Split Boundaries & Hard Migration Rules (`D-02`)

Rule: **Every import site in `strands_code_cli/`, `tests/`, and `scripts/` MUST be updated directly to the canonical submodule (zero re-export facades on the 6 split monoliths).** Verify with `rg` + `pytest` after each wave.

1. **`model/model_switch.py` → `model/` (`Wave 2`):**
   - `model/history.py`: `RichHistory`, `convert_history`, `prepare_resumed_history`, `canonical_prefix_hash`, `to_stash_json`, `from_stash_json`, `_convert_reasoning_block`, `_canonical_block` (with `_LEGACY_TRACE_LABELS` deleted).
   - `model/discovery.py`: `discover_bedrock_models`, `discover_google_models`, `discover_anthropic_models`, `discover_openai_models`, `discover_meta_models`, client/timeout helpers.
   - `model/resolve.py`: `resolve_harness_model`, `_target_openai_effort`, `_openai_effort_spec`, `configure_openai_for_model`, `configure_gemini_for_model`, `build_meta_model`, `_configure_openai_or_meta_base_url`, `_custom_web_fetch_model`, `_reconcile_web_search_tool`, `reconcile_delegate_builtin_tools`, `validate_routed_effort`.
   - `model/model_switch.py`: lightweight switch orchestration (`apply_switch`, `ModelState`, `build_switch_target`, capability checks — `< 550` LOC).

2. **`memory/marketplace.py` → `memory/` (`Wave 2`):**
   - `memory/_github.py`: HTTPS tarball/API fetch, redirect header stripping, `GITHUB_TOKEN`/`GH_TOKEN` isolation, `2 MiB` JSON bounds.
   - `memory/_archive.py`: deny-first archive unpack, symlink/hardlink/size/file caps, `Skill.from_file` validation, staging swaps.
   - `memory/_catalog.py`: marketplace add/update/browse/list/remove, slug normalization, `scripts/*` inspection & diff summaries.
   - `memory/_lock.py`: `skills-lock.json` read/write/validation (`load_lockfile`, `save_lockfile`, `_validate_sync_source`, hash helpers).
   - `memory/marketplace.py`: high-level coordinator entrypoints (`install_marketplace_skill`, `sync_marketplace_skills`, `verify_installed_marketplace_skills`, `remove_installed_skill`).

3. **`routing/core.py` → `routing/` (`Wave 3`):**
   - `routing/strategy.py`: `DecisionStrategy`, `RoutingState`, strategy load/save, engine ordering, `_candidate_skip_reason`, chain skip notes.
   - `routing/validate.py`: `validate_strategy_payload`, `preflight_*`, `local_engine_ready`, `native_engine_ready`, `decisions_api_engine_ready`, `openrouter_engine_ready`.
   - `routing/questions.py`: interactive `/route` clarifying question prompts & sanitized `ask_text` formatting.
   - `routing/core.py`: `decide()`, dual-call routing decision runner, record/telemetry helpers (dead transport aliases `lines 62-73` removed).

4. **`sandbox/box.py` → `sandbox/` (`Wave 3`):**
   - `sandbox/providers.py`: 7+2 provider egress profiles, auto-detection, `_resolve_monty_binary`, `provider_egress_rules`.
   - `sandbox/render.py`: `box.toml` / `policy.dw` / `_render_agent_env` template generation & validation.
   - `sandbox/doctor.py`: `discover_box_binaries`, Linux kernel/`userns`/x86_64 diagnostics, `_first_non_writable_tool`.
   - `sandbox/cli.py`: `box_app` Typer commands (`init`, `doctor`, `run`) + launch preflight checks.
   - `sandbox/box.py`: shared repo hash/path helpers & top-level `box_init`/`box_doctor`/`box_run` orchestration.

5. **`dispatch/core.py` → `dispatch/` (`Wave 4`):**
   - `dispatch/route_setup.py`: `/route setup`, manual picker, decision-model catalog picker, `_setup_decision_entries`.
   - `dispatch/model_picker.py`: `/model` interactive & direct switch dispatch, capability display.
   - `dispatch/skills_cmd.py`: `/skills` command suite (marketplace, browse, install, update, sync, show, remove, reload).
   - `dispatch/memory_cmd.py`: `/memory` commands (`mode`, `curate`, `list`, `edit`, etc.).
   - `dispatch/session_cmd.py`: `/session`, `/resume`, `/diff`, `/compact`, `/context`, `/cost`, `/policy` handlers.
   - `dispatch/core.py`: `dispatch_slash()`, `SlashContext`, `DispatchOutcome`, top-level command table (`< 450` LOC).

6. **`loop/core.py` → `loop/` (`Wave 4`):**
   - `loop/history.py`: boundary flush, history compaction UI hook (`compact_now`), `/btw` history persistence, session restore helpers.
   - `loop/routing_hook.py`: `_route_pre_turn`, `_route_side_spawn`, `_apply_routed_pick`, model restore between turns.
   - `loop/memory_review.py`: curate queue review prompts, `_review_silent`, auto-apply `"promoted"` logic.
   - `loop/metrics.py`: turn metrics accounting, `_format_turn_usage`, cost/usage extraction.
   - `loop/core.py`: `run_loop` & turn execution orchestration (`maybe_auto_compact` retired in favor of harness `context_manager="auto"`).

---

## 4. `CC <= 10` Refactoring Patterns (`D-03`)

To drop all `268` `CC >= 11` functions cleanly without duplicating logic:
1. **Replace branching `if/elif` chains with declarative dicts/tables** (e.g., `_check_explicit_provider`, `price_table`, `_render_agent_env`, `_setup_pick_candidates_typed`, `_validate_rule`).
2. **Extract cohesive single-purpose helpers** with early returns and shallow nesting (`<= 2` levels) per behavior phase (e.g., `run_loop` → `_handle_slash_turn`, `_prepare_prompt_turn`, `_execute_model_turn`, `_finalize_turn`).
3. **In `tests/` & `scripts/`:**
   - Replace mega-assertion test functions (`CC 12–21` like `test_parity_mantle_vendor_...`, `test_all_seven_plus_two_egress_profiles`, `test_meta_muse_static_pricing_...`) with `@pytest.mark.parametrize(...)` tables or clean test-local helper functions (`_assert_*`), keeping test count and assertions 100% intact.
   - Ensure helper refactoring NEVER reduces assertion coverage or silently swallows errors.
