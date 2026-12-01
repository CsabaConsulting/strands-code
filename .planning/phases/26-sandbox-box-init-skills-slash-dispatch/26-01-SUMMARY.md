---
phase: 26-sandbox-box-init-skills-slash-dispatch
plan: "01"
subsystem: sandbox
tags: [strands-box, egress, litellm, virtualenv, dogwood, apparmor, v0.3.3]
requires: []
provides:
  - "Dynamic `_openrouter_egress_specs(env)` emitting `env://LITELLM_API_KEY` when `LITELLM_API_KEY` is set and `OPENROUTER_API_KEY` is unset (preferring `OPENROUTER_API_KEY` when both are set), keeping companion `openrouter_models` policy-only entry (`D-01`)"
  - "Read-only cross-repo CLI virtualenv (`cli_venv_dir`, `cli_venv_bin`) in `resolve_runtime_paths()` (`read` + `site-packages` `exec` + `cli_venv_bin`-first launcher/`monty`/tool lookup + `PATH` prepend via `_validated_agent_path`), guarded by `_REFUSED_ROOTS` and never added to `write` (`D-02`)"
  - "Non-aborting `_first_non_writable_tool()` fallback across remaining bin dirs (`cli_venv_bin`, `venv_bin`) and `PATH` when a candidate inside writable `ws/.venv/bin` is rejected (`D-02`)"
  - "Verified `strands-agents/box v0.3.1–v0.3.3` compatibility (3-binary layout, `EXPERIMENTAL_X86_SUPPORT`, `box run --config`, canonical lowercase egress hosts per `#553`) documented in `docs/QUICKSTART.md` and covered by regression tests (`D-05`)"
affects:
  - strands_code_cli/sandbox/providers.py
  - strands_code_cli/sandbox/render.py
  - tests/sandbox/test_box.py
  - docs/QUICKSTART.md
tech-stack:
  added: []
  patterns:
    - "Multi-venv bin search (`_unique_bin_dirs`, `_normalize_bin_dirs`, `_first_existing_file`, `_venv_site_packages_dirs`) keeping `cli_venv_dir` strictly read-only while workspace `[tool.*]` read grants stay scoped to `ws/.venv`"
    - "Dual-env `openrouter` egress helper matching peer `google`/`meta`/`github_skills` pattern (`_openrouter_egress_specs`)"
key-files:
  created:
    - .planning/phases/26-sandbox-box-init-skills-slash-dispatch/26-01-SUMMARY.md
  modified:
    - strands_code_cli/sandbox/providers.py
    - strands_code_cli/sandbox/render.py
    - tests/sandbox/test_box.py
    - docs/QUICKSTART.md
decisions:
  - "Extracted `_distinct_cli_venv_dir()`, `_unique_bin_dirs()`, `_normalize_bin_dirs()`, `_first_existing_file()`, and `_venv_site_packages_dirs()` in `strands_code_cli/sandbox/providers.py` so every function remains at `CC <= 10` (`resolve_runtime_paths` at `B (9)`, `_render_agent_env` unchanged at `B (10)`)"
  - "Updated `test_box_name_cap_and_in_workspace_tools_skipped` in `tests/sandbox/test_box.py` to pass explicit `python_executable=py_bin` (hermetic against the test runner's own `.venv/bin/{pytest,ruff}` now searched as `cli_venv_bin`) and assert non-writable `PATH` fallback safety instead of the pre-Bug-#3 early-return assumption"
requirements-completed:
  - SANDBOX-03
status: complete
completed: "2026-12-01T08:28:21Z"
---

# Phase 26 Plan 01: Strands Box `LITELLM_API_KEY` Egress, Cross-Repo Read-Only CLI Venv & `v0.3.3` Audit

Fixed all 3 Strands Box `box init` bugs (`SANDBOX-03`, `D-01`, `D-02`), verified `strands-agents/box v0.3.1–v0.3.3` compatibility (`D-05`), and added hermetic regression coverage plus `docs/QUICKSTART.md` updates.

## Summary of Changes
- **Dynamic `openrouter` Dual-Env Egress (`D-01`, `T-26-03`):**
  - Removed `"openrouter"` from `_STATIC_EGRESS_SPECS` and added `_openrouter_egress_specs(env)` in [strands_code_cli/sandbox/providers.py](../../../strands_code_cli/sandbox/providers.py), wired cleanly in `_provider_egress_entries()`.
  - Emits `secret.ref = "env://LITELLM_API_KEY"` when `LITELLM_API_KEY` is non-empty and `OPENROUTER_API_KEY` is unset (preferring `"env://OPENROUTER_API_KEY"` when both are set), keeping the companion secret-less `openrouter_models` (`openrouter.ai/api/v1/models*`) Dogwood-only rule.
- **Cross-Repo Read-Only CLI Venv & Tool `PATH` Fallback (`D-02`, `T-26-01`, `T-26-02`):**
  - Added `_resolve_cli_venv_dir()`, `_distinct_cli_venv_dir()`, `_unique_bin_dirs()`, `_normalize_bin_dirs()`, `_first_existing_file()`, and `_venv_site_packages_dirs()` in [strands_code_cli/sandbox/providers.py](../../../strands_code_cli/sandbox/providers.py).
  - Updated `resolve_runtime_paths()` to expose `cli_venv_dir` and `cli_venv_bin` (distinct from workspace `venv_dir`, guarded by `_valid_nonroot_dir` / `_REFUSED_ROOTS`), add `cli_venv_dir` to `read` only (never `write`), add `cli_venv_dir/lib/python*/site-packages` to `exec` via `_python_extension_exec_dirs()`, and search `(cli_venv_bin, venv_bin)` in `_resolve_cli_command()`, `_resolve_monty_binary()`, and `_resolve_tool_commands()` before `PATH`.
  - Fixed `_first_non_writable_tool()` to continue checking remaining bin directories and `PATH` segments when a writable `ws/.venv/bin` binary is rejected by `_usable_non_writable_candidate()`.
  - Updated `_validated_agent_path()` and `_render_agent_env()` in [strands_code_cli/sandbox/render.py](../../../strands_code_cli/sandbox/render.py) to prepend deduplicated `(cli_venv_bin, venv_bin)` to `[agent.env].PATH` while keeping `_tool_read_dirs()` scoped to workspace `venv_dir`.
- **Regression Tests & `strands-agents/box v0.3.3` Verification (`D-05`):**
  - Updated `test_box_name_cap_and_in_workspace_tools_skipped` and added `TestPhase26BoxInitFixes` (`test_openrouter_uses_litellm_api_key_when_primary_unset`, `test_cross_repo_cli_venv_is_readonly_and_wired_for_exec_launcher_monty`, `test_cli_venv_refused_roots_excludes_usr_python`, `test_first_non_writable_tool_falls_back_to_path_when_ws_venv_writable`, `test_v033_egress_hosts_canonical_lowercase_and_no_trailing_dot`) in [tests/sandbox/test_box.py](../../../tests/sandbox/test_box.py).
  - Updated the `openrouter` egress row (`env://OPENROUTER_API_KEY` or `LITELLM_API_KEY`) and added the cross-repo CLI venv + `strands-agents/box v0.3.1–v0.3.3` verified compatibility note in [docs/QUICKSTART.md](../../../docs/QUICKSTART.md).

## Deviations from Plan
- **Updated pre-existing test expectation for Bug #3 (`[Rule 1 - Bug]` / stale assertion):** `TestBoxConfigGenerationAndEgress.test_box_name_cap_and_in_workspace_tools_skipped` in [tests/sandbox/test_box.py](../../../tests/sandbox/test_box.py) previously omitted `python_executable` (picking up the test runner's own `.venv/bin/{pytest,ruff}` as `cli_venv_bin`) and asserted the pre-Phase-26 early-return behavior (`"pytest" not in tools_sys` even when `/usr/bin` was on `PATH` and `/usr/bin/pytest` existed). Updated it to pass `python_executable=py_bin` and assert `git` resolves + `_assert_no_writable_tools(parsed_sys)`.
- **Split `/usr/bin/python3` assertion into its own test method:** Moved the `_REFUSED_ROOTS` `/usr/bin/python3` check into `TestPhase26BoxInitFixes.test_cli_venv_refused_roots_excludes_usr_python` to keep every test method at `CC <= 10` (`xenon --max-absolute B`).

## Verification
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/sandbox/ -q` (`58 passed, 1 deselected` — integration test deselected by default).
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q` (`2268 passed, 20 deselected`).
- `uv run --group dev ruff check strands_code_cli tests scripts` (`All checks passed!`).
- `uv run --group dev ruff format --check strands_code_cli tests scripts` (`186 files already formatted`).
- `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts` (passed; `CC <= 10`).
- `uv run --group dev lint-imports` (`5 kept, 0 broken`).
- `uv lock --check` (`Resolved 143 packages in 2ms`) and `git diff ee42ea2 -- strands_code_agent/` empty (`D-24`).

## Self-Check: PASSED
