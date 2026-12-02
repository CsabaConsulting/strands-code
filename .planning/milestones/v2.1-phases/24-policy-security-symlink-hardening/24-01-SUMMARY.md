---
phase: 24-policy-security-symlink-hardening
plan: "01"
subsystem: policy
tags: [security, policy, scope, git-fetch, env-unwrap, codeact, horizontal-backport]
requires: []
provides:
  - "Exact-file and directory-rooted glob `_rule_base_dir()` + `default_roots()` in `strands_code_cli/policy/scope.py` (`SEC-01`/`D-01`)"
  - "Default-root fallback confinement (`_default_scope_roots`) in `strands_code_cli/policy/core.py` (`SEC-01`/`D-01`)"
  - "Strict read-only `git fetch` safe-flag allowlist (`_is_safe_git_fetch_args`) in `strands_code_cli/policy/core.py` (`SEC-02`/`D-02`)"
  - "Shared exec-wrapper deny-candidate unwrapping (`shell_deny_candidates`, `_unwrap_env_wrapper`, `_unwrap_exec_wrapper`) in `strands_code_cli/policy/core.py`, delegated by `policy/codeact.py` and horizontally backported to `shell` `[[deny]]` rules ONLY (`SEC-03`/`D-03`)"
affects:
  - strands_code_cli/policy/scope.py
  - strands_code_cli/policy/core.py
  - strands_code_cli/policy/codeact.py
  - tests/policy/test_policy.py
  - tests/policy/test_tool_surface.py
  - tests/policy/test_diff_gate.py
  - tests/policy/test_codeact.py
tech-stack:
  added: []
  patterns:
    - "Exact-file `_rule_base_dir()` returns `Path(expanded)` instead of `.parent`, while filename-prefix globs return `None`"
    - "Fallback `decide()` confinement uses canonical `default_roots(base)` (`base`, `/tmp`) after `_check_allow_rules()`"
    - "Strict allowlist over denylist for `git fetch` zero-prompt `Allow()` fast path"
    - "Shared `shell_deny_candidates()` in `policy/core.py` imported downward by `policy/codeact.py` and scoped strictly to `not is_allow and tool_name == 'shell'`"
key-files:
  created:
    - .planning/phases/24-policy-security-symlink-hardening/24-01-SUMMARY.md
  modified:
    - strands_code_cli/policy/scope.py
    - strands_code_cli/policy/core.py
    - strands_code_cli/policy/codeact.py
    - tests/policy/test_policy.py
    - tests/policy/test_tool_surface.py
    - tests/policy/test_diff_gate.py
    - tests/policy/test_codeact.py
decisions:
  - "Dropped unused `policy` parameter on `_decide_file_tool` and `_decide_read_or_search_tool` since fallback confinement strictly uses `_default_scope_roots(base)`"
  - "Extracted `_match_shell_deny_rule` and `_is_positive_ascii_int` / `_extract_env_split_payload` to keep every modified/new function within `xenon --max-absolute B` (`CC <= 10`)"
requirements-completed:
  - SEC-01
  - SEC-02
  - SEC-03
status: complete
metrics:
  tasks: 3
  commits: 0
  plan_head_before: f1d0dfc2fd0ad7e52d13e1f712be7fe894c3f6f2
  completed: "2026-11-30T02:15:40Z"
---

# Phase 24 Plan 01: Policy Scope, `git fetch` Allowlist & `env -S` Deny Unwrapping Summary

**Closed `SEC-01`, `SEC-02`, and `SEC-03` across `policy/scope.py`, `policy/core.py`, and `policy/codeact.py` in strict RED -> GREEN TDD order with shared DRY helpers and full static gate compliance.**

## Tasks Executed

### Task 1 (`tracer`, TDD): Exact-file `_rule_base_dir` & fallback confinement (`SEC-01`, `D-01`)
- **RED:** Added failing tests in `tests/policy/test_tool_surface.py` (`test_exact_file_and_prefix_glob_rule_base_dir`, `test_exact_file_and_root_symlink_effective_roots`), `tests/policy/test_policy.py` (`test_sec01_exact_file_and_glob_allow_rules_do_not_widen_fallback`), and `tests/policy/test_diff_gate.py` (`test_exact_file_write_allow_rule_confines_gate_and_stash_to_target_only`). Confirmed 3 failures before implementation.
- **GREEN:**
  - `strands_code_cli/policy/scope.py`: Extracted `_first_glob_index(text)` and `default_roots(cwd)`. Updated `_rule_base_dir(pattern)` to return `Path(expanded)` (never `.parent`) when no glob characters appear, `Path(head)` for directory-rooted globs ending with `/`, and `None` for filename-prefix globs (`/home/u/notes*`, `/tmp*`) or `/`. Updated `effective_roots()` to reuse `default_roots(cwd)`.
  - `strands_code_cli/policy/core.py`: Added `_default_scope_roots(base)` delegating to `scope.default_roots(base)` and confined `_decide_file_tool()` and `_decide_read_or_search_tool()` strictly to `_default_scope_roots(base)` while leaving `_check_allow_rules()` intact.
  - Verified `diff_gate` (`make_gated_write`, `_validate_stashed_target`) and `policy_gate` (`_preview_roots`) work cleanly with exact-file `effective_roots()`.

### Task 2 (`auto`, TDD): Strict `git fetch` read-only flag allowlist (`SEC-02`, `D-02`)
- **RED:** Added `test_sec02_git_fetch_strict_safe_allowlist` in `tests/policy/test_policy.py` covering safe forms (`git fetch`, `git fetch origin`, `--dry-run`, `-q`/`--quiet`, `-v`/`--verbose`, `--tags`, `--no-tags`, `--all`, `--no-recurse-submodules`, positive-int `--depth`/`--jobs`, `--`), disallowed abbreviated/mutating/bundled flags (`--upload=id`, `--for`, `--pru`, `-p`, `-P`, `-f`, `-u`, `-c`, `-af`, `-pf`, `-fu`, `--depth=0`, `--jobs=0`, `-- --upload-pack=id`), and unsafe positionals (`+main:main`, `https://`, `http://`, `ssh://`, `file:///`, `FILE:///`, `ext::`, `fd::`). Confirmed failure on `--upload=id` before implementation.
- **GREEN:** Replaced `_FETCH_DISALLOWED_GIT_FLAGS` in `strands_code_cli/policy/core.py` with `_FETCH_SAFE_STANDALONE_FLAGS` and `_FETCH_SAFE_VALUE_FLAGS`, decomposed into `_is_positive_ascii_int`, `_is_safe_git_fetch_positional`, `_advance_git_fetch_flag`, and `_is_safe_git_fetch_args`.

### Task 3 (`auto`, TDD): Glued/recursive `env -S` unwrapping & `policy/core.py` horizontal backport (`SEC-03`, `D-03`)
- **RED:** Added failing tests in `tests/policy/test_codeact.py` (`test_sec03_env_split_glued_recursive_and_codeact_shell_deny`) and `tests/policy/test_policy.py` (`test_sec03_shell_deny_unwraps_wrappers_without_widening_allow`). Confirmed failures on glued `-Scurl https://x` and `decide("shell", ...)` with `env -S "FOO=1 curl https://x"`.
- **GREEN:**
  - `strands_code_cli/policy/core.py`: Hosted `_ENV_ARG_FLAGS`, `_EXEC_WRAPPER_ARG_FLAGS`, `_split_env_inline`, `_extract_env_split_payload`, `_unwrap_env_wrapper` (handling glued `-S<payload>` and bounded recursive unwrapping up to `_depth < 4`), `_unwrap_exec_wrapper`, and `shell_deny_candidates`. Horizontally backported `shell_deny_candidates` into `_match_command_rule` via `_match_shell_deny_rule` strictly when `not is_allow and tool_name == "shell"`, leaving `is_allow=True` and non-shell tools untouched.
  - `strands_code_cli/policy/codeact.py`: Removed duplicate wrapper implementation, imported `shell_deny_candidates` + explicit re-exports `_unwrap_env_wrapper as _unwrap_env_wrapper` and `_unwrap_exec_wrapper as _unwrap_exec_wrapper`, and aliased `_codeact_shell_deny_candidates = shell_deny_candidates`.

## Deviations from Plan

### Sandbox Commit Constraint
- `git commit` could not run inside the sandbox because `.git/index.lock` is on a read-only filesystem (`fatal: Unable to create '/home/csaba/repos/AWS/strands-code/.git/index.lock': Read-only file system`). Per Wave 1 execution instructions, changes remain cleanly unstaged/staged-ready in the working tree for orchestrator commit before Wave 2.

### Complexity Refactoring (within plan scope)
- Split `test_exact_file_and_prefix_glob_rule_base_dir_and_effective_roots` into two smaller tests (`test_exact_file_and_prefix_glob_rule_base_dir` and `test_exact_file_and_root_symlink_effective_roots`) in `tests/policy/test_tool_surface.py` after `xenon` flagged the combined test at rank `C`.
- Extracted `_is_positive_ascii_int` and `_match_shell_deny_rule` in `strands_code_cli/policy/core.py` to keep all functions within `xenon --max-absolute B` (`CC <= 10`).

## Verification Outputs

Executed after the final edit:
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/policy/ -q` -> `384 passed in 9.97s`
- `uv run --group dev ruff check strands_code_cli tests/policy` -> `All checks passed!`
- `uv run --group dev ruff format --check strands_code_cli/policy tests/policy` -> `18 files already formatted`
- `uv run --group dev xenon --max-absolute B strands_code_cli/policy tests/policy` -> exited `0` (`CC <= 10`)
- `uv run --group dev lint-imports` -> `Analyzed 77 files, 305 dependencies. ... Contracts: 5 kept, 0 broken.`
- `git diff ee42ea2 -- strands_code_agent/` -> empty (`D-24` preserved)
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/cost/test_cost_context.py -q` -> `94 passed, 2 warnings in 8.61s`
- `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts` -> exited `0`

## Self-Check: PASSED
- All 7 target files modified cleanly; `24-01-SUMMARY.md` created on disk.
- All policy tests, `test_cost_context.py`, `ruff`, `xenon`, `lint-imports`, and `D-24` checks passed after final edit.
