# Phase 24 Plan Check

**Phase:** `24-policy-security-symlink-hardening`
**Plans Checked:** `24-01-PLAN.md`, `24-02-PLAN.md`, `24-VALIDATION.md`
**Verdict:** `ISSUES_FOUND` *(0 blockers, 0 warnings, 1 info — advisory only, no revision required)*

---

## Summary Verification Table

| Dimension / Check | Scope | Result | Verified Evidence |
|---|---|---|---|
| **1. Requirement Coverage** | `SEC-01`..`SEC-04`, 6 todo bugs | **PASS** | `24-01-PLAN.md` claims `SEC-01`, `SEC-02`, `SEC-03`; `24-02-PLAN.md` claims `SEC-04`. All 6 findings in `.planning/todos/pending/2026-11-29-fix-policy-security-bugs.md` plus `D-03` horizontal backport are mapped to concrete tasks. |
| **2. Context Compliance (`D-01`..`D-04`) & Scope Reduction** | `24-CONTEXT.md` | **PASS** | All locked decisions (`D-01`..`D-04`) are implemented at full scope with zero scope reduction; `Phases 25–29` deferred items remain excluded. |
| **3. Task Completeness & Must-Haves** | `24-01` (3 tasks), `24-02` (2 tasks) | **PASS** | Every task has `<files>`, `<read_first>`, `<behavior>`, `<action>`, `<verify><automated>`, and `<done>`. `must_haves` truths/artifacts/key_links trace directly to `SEC-01`..`SEC-04`. |
| **4. Dependencies & Wave Ordering** | `24-01` (W1) -> `24-02` (W2) | **PASS** | Acyclic (`24-01` `depends_on: []`, `24-02` `depends_on: ["24-01"]`), no same-wave coupling. |
| **5. Existing Test Contracts** | `tests/policy/`, `tests/test_platform_io.py`, `tests/ui/test_attachments.py`, `tests/memory/test_memory_curate.py` | **PASS** | Preserves `/opt/granted/*.md`, `~/notes/**`, `<tmp>/extra/*`, `/tmp*` (`Path("/") not in roots`), `git fetch origin`, `test_nyquist_codeact_shell_unwrap_edges` (`_unwrap_env_wrapper`, `_unwrap_exec_wrapper`), `test_nyquist_umask_fallback_and_roots_edge_cases`, and `test_scan_shallow_reads_only_listed_sources`. |
| **6. `D-01` / `SEC-01` Edge Cases** | `scope.py`, `core.py`, `diff_gate.py`, `policy_gate.py`, `attachments.py` | **PASS** | `canonical == real_root` admits exact-file `write`/`edit`/`read`/attachment while `real_root in canonical.parents` excludes siblings and parent dirs; `_decide_file_tool` and `_decide_read_or_search_tool` use `default_roots(base)` while preserving `"is outside the allowed roots:"` for `policy_gate._is_outside_scope_prompt`; `diff_gate._validate_stashed_target` and `attachments.discover_workspace_files` (`if extra.is_dir()`) remain aligned. |
| **7. `D-02` / `SEC-02` Edge Cases** | `core.py:_is_safe_git_fetch_args` | **PASS** | Exact flag matching rejects uppercase (`-Q`, `--DRY-RUN`), abbreviations (`--upload=`, `--for`, `--pru`, `--upd`, `--rec`), bundled flags (`-af`, `-pf`, `-fu`), `-p`/`-P`/`-f`/`-u`/`-c`, non-positive/non-ASCII `--depth`/`--jobs`, `-- --upload-pack=id`, `+` refspecs, `::`, `://`, and case-insensitive `file:`, while keeping `git fetch origin` and safe read-only forms `Allow()`. |
| **8. `D-03` / `SEC-03` Edge Cases** | `core.py`, `codeact.py` | **PASS** | Recursive `_unwrap_env_wrapper(..., _depth=0)` bounded at depth 4; unclosed quote fallback `parts[idx + 1 :]` preserves existing `test_codeact.py:1097-1102` assertions; `is_allow=True` remains strictly gated against unwrapping (`not is_allow and tool_name == "shell"`), while `[[deny]]` handles `sh -c "env FOO=1 curl ..."`, glued `-S<payload>`, and inline flags/`KEY=VALUE`. *(See Info #1 on `ruff F401` re-export syntax in `codeact.py`.)* |
| **9. `D-04` / `SEC-04` Edge Cases** | `platform_io.py`, `attachments.py`, `memory_file.py` | **PASS** | `hit_stop` prevents `refuse_symlink(..., max_ancestors=1)` on direct children of trusted symlinked roots while still rejecting leaf symlinks and `/`-child orphans; `_walk_root_pairs` orders `(raw_cwd, real_base)` before `(/tmp, real_tmp)` and `roots`; `_ScanReader.read` via `_is_scan_forbidden` skips symlinked `.agent/` dirs and symlinked files during `scan_repo()` while allowing direct children of a symlinked repo root and keeping `load_memory()` fail-loud. |
| **10. Architecture, Complexity & `D-24`** | `import-linter`, `radon`/`xenon`, `tests/cost/test_cost_context.py` | **PASS** | `lint-imports` baseline is `5 kept, 0 broken`; moving wrapper helpers to `policy/core.py` keeps `policy/codeact.py -> policy/core.py` strictly downward (zero cycle). Live `radon cc` confirms helpers stay `<= 10` (`_ScanReader.read` drops `10 -> 9`; `_resolve_attachment_target` & `prepare_turn_prompt` stay at `10` with zero new branches). `strands_code_agent/` untouched (`D-24`). |
| **11. Validation & Path Resolvability** | `24-VALIDATION.md`, `<verify>` commands | **PASS** | All referenced source and test files exist on `HEAD`; all `<automated>` commands are read-only test/lint/complexity checks matching `24-VALIDATION.md`. |

---

## Findings

### Advisories (info)

**1. [claudemd_compliance / lint] Explicit re-export syntax for `_unwrap_env_wrapper` and `_unwrap_exec_wrapper` in `policy/codeact.py`**
- **Plan:** `24-01`
- **Task:** `3`
- **Required property:** Re-exported private helpers in `strands_code_cli/policy/codeact.py` pass `ruff check` (`F401`) while keeping `tests/policy/test_codeact.py:1091-1094` imports working.
- **Evidence:** `24-01-PLAN.md` Task 3 instructs `codeact.py` to import `_unwrap_env_wrapper`, `_unwrap_exec_wrapper`, and `shell_deny_candidates` from `strands_code_cli.policy.core` (aliasing `_codeact_shell_deny_candidates = shell_deny_candidates`). Because `codeact.py` will no longer call `_unwrap_env_wrapper` or `_unwrap_exec_wrapper` directly, a plain `from strands_code_cli.policy.core import _unwrap_env_wrapper, _unwrap_exec_wrapper` would trigger `ruff` `F401` (`select = ["E", "F", "I"]` in `pyproject.toml:89`).
- **Example fix (non-binding):** Use explicit re-export syntax (`_unwrap_env_wrapper as _unwrap_env_wrapper`, `_unwrap_exec_wrapper as _unwrap_exec_wrapper`) in `policy/codeact.py`, or update `tests/policy/test_codeact.py:1091-1094` to import them from `policy.core`.

---

## Structured Issues

```yaml
issues:
  - plan: "24-01"
    dimension: "claudemd_compliance"
    severity: "info"
    required_property: "Re-exported helpers in policy/codeact.py pass ruff F401 while preserving test_codeact.py imports"
    description: "Task 3 imports _unwrap_env_wrapper and _unwrap_exec_wrapper into policy/codeact.py solely for consumer/test compatibility; without explicit `as` re-export (or updating tests/policy/test_codeact.py:1091), ruff F401 will flag unused imports."
    task: 3
    fix_hint: "Import with explicit `as` re-export (`_unwrap_env_wrapper as _unwrap_env_wrapper`, `_unwrap_exec_wrapper as _unwrap_exec_wrapper`) in policy/codeact.py or import from policy.core in tests/policy/test_codeact.py."
```

## Recommendation

0 blocker(s), 0 warning(s), 1 info. Advisory only — no revision required; ready for `/gsd-execute-phase 24`.
