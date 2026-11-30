---
phase: 24-policy-security-symlink-hardening
verified: 2026-11-30T06:39:25Z
head: 6eacff7
status: passed
score: 4/4
requirements_verified:
  - SEC-01
  - SEC-02
  - SEC-03
  - SEC-04
behavior_unverified: 0
---

# Phase 24 Verification Report (`SEC-01`..`SEC-04`)

**Phase Goal:** Eliminate the 3 HIGH policy/shell/RCE bypasses and fix 3 symlink-boundary false refusals/leaks without breaking any existing policy or attachment contracts.
**Verified on `HEAD`:** `6eacff7` (`24-01`: `def4ef2`, `24-02`: `6eacff7`)
**Status:** **PASSED (`4/4` Success Criteria, `4/4` Requirements, `7/7` Threat Mitigations)**

---

## 1. Roadmap Success Criteria Verification

| # | Success Criterion | Status | Codebase & Live Probe Evidence |
|---|---|---|---|
| 1 | Allowing a single file via `read("~/notes.txt")` (`_rule_base_dir`) never unlocks unrelated files or subdirectories under `Path.home()`, and single-file `write`/`edit` allow rules do not widen `diff_gate` or `_decide_file_tool` confinement to sibling paths. | ✓ VERIFIED | `strands_code_cli/policy/scope.py:61-84` (`_first_glob_index`, `_rule_base_dir`) returns `Path(expanded)` (never `.parent`) for exact-file patterns (`~/notes.txt`), `Path(head)` for directory-rooted globs ending with `/` (`/opt/granted/*.md`, `~/notes/**`), and `None` for filename-prefix globs (`~/notes*`, `/tmp*`) or `/`. `strands_code_cli/policy/core.py:1075-1133` confines `_decide_file_tool()` and `_decide_read_or_search_tool()` strictly to `_default_scope_roots(base)` -> `default_roots(base)` (`base`, `/tmp`), while `_check_allow_rules()` (`core.py:1327-1346`) admits exact matching rules first. `diff_gate._gate_and_apply` (`:365`) and `_validate_stashed_target` (`:400-405`) use `effective_roots(cwd, policy, tool_name=op)` which admits only the exact file path in `confine()` (`scope.py:55`). Live probe confirmed `read("~/notes.txt")` allows `~/notes.txt`, prompts on `~/.kube/config`, keeps `home.resolve() not in roots`, and `write("/opt/sec01-probe-home/notes.txt")` denies `other.txt` in `decide()` and `confine()`. |
| 2 | `is_fetch_get` uses a strict read-only `git fetch` allowlist rejecting abbreviated `--upload=` prefixes, mutating short flags (`-p`, `-P`), bundled short flags (`-af`, `-pf`, `-fu`), and forced `+` refspecs while keeping `git fetch origin` auto-allowed. | ✓ VERIFIED | `strands_code_cli/policy/core.py:215-228,943-994` replaces the prior denylist with `_FETCH_SAFE_STANDALONE_FLAGS` (`--dry-run`, `-q`, `--quiet`, `-v`, `--verbose`, `--tags`, `--no-tags`, `--all`, `--no-recurse-submodules`), `_FETCH_SAFE_VALUE_FLAGS` (`--depth`, `--jobs`) requiring `_is_positive_ascii_int`, `--` positional-only transition, and `_is_safe_git_fetch_positional()` rejecting leading `-`/`+`, `::`, `://`, and `file:`. Live probe confirmed `git fetch origin` -> `Allow()`, while `--upload=id`, `--upload="sh -c 'echo x'"`, `-p`, `-P`, `-af`, `-pf`, `-fu`, `+main:main`, `-- +main:main`, `--depth=²`, and `--jobs=0` all return `False` from `is_fetch_get` and `Prompt` from `decide()`. |
| 3 | `codeact_shell` `[[deny]]` candidate unwrapping handles glued `env -S<payload>` and continues stripping `env` flags and `KEY=VALUE` assignments after splitting `-S`. | ✓ VERIFIED | `strands_code_cli/policy/core.py:709-834` hosts `_extract_env_split_payload` (handling `-S`, `--split-string`, `--split-string=`, and glued `-S<payload>` via `tok.startswith("-S") and len(tok) > 2`), `_split_env_inline`, and recursive `_unwrap_env_wrapper(..., _depth <= 4)` inside `shell_deny_candidates()`. `strands_code_cli/policy/codeact.py:32-38,380,437-440` imports `shell_deny_candidates` downward (`_codeact_shell_deny_candidates = shell_deny_candidates`), and `core.py:818-823` (`_match_command_rule`) horizontally backports `_match_shell_deny_rule` strictly when `not is_allow and tool_name == "shell"` (leaving `is_allow=True` at `core.py:824-834` untouched). Live probe confirmed `Deny` on `env -S "FOO=1 curl https://x"`, `env -Scurl https://x`, `/usr/bin/env -S "FOO=1 curl https://x"`, and `env -S "-i -u PATH FOO=1 nice -n 5 curl https://x"` in both `decide("shell", ...)` and `codeact_shell()`, while `[[allow]] command = "curl"` returned `Prompt` on `env curl ...` and `env -S 'FOO=1 curl ...'`. |
| 4 | `refuse_symlink_under_roots`, `@<path>` attachment traversal under a symlinked `cwd`/macOS `/tmp`, and `scan_repo()` reading `.agent/policy.toml` handle workspace root vs intermediate symlinks consistently and pass all new + existing tests cleanly under `ruff`, `xenon`, and `lint-imports`. | ✓ VERIFIED | `strands_code_cli/platform_io.py:66-103` extracts `_root_stop_set` and guards `refuse_symlink(target, label, max_ancestors=1)` on `not checked_parent and not hit_stop`, allowing direct children of trusted symlinked roots while still rejecting leaf symlinks (`target.is_symlink()`). `strands_code_cli/dispatch/attachments.py:301-340,548-572,627-635` adds `_walk_root_pairs` anchoring `(raw_cwd, real_base)` and `(Path("/tmp"), Path(os.path.realpath("/tmp")))` and threads `raw_cwd` into `_initial_symlink_walk_cursor` and `_refuse_token_symlinks`. `strands_code_cli/memory/memory_file.py:405-438,648-654` adds `_is_scan_forbidden` calling `refuse_symlink_under_roots(path, (root,), "repo scan file")` inside `_ScanReader.read()`, skipping symlinked `.agent/` during `scan_repo()` while allowing direct children of a symlinked workspace root and keeping `load_memory()` (`:216`) fail-loud. Live probes + full test suite + all static CI gates passed on `HEAD`. |

---

## 2. Requirements Coverage (`REQUIREMENTS.md`)

| Requirement | Source Plan | Description | Status | Evidence |
|---|---|---|---|---|
| `SEC-01` | `24-01` | Exact-file allow rules in `_rule_base_dir` and prefix globs do not widen `effective_roots()` or fallback confinement in `core.py`/`diff_gate.py`/`policy_gate.py`. | ✓ SATISFIED | `scope.py:61-135`, `core.py:1075-1133`, `diff_gate.py:337,365,400-405`, `policy_gate.py:326-340,679`; `tests/policy/test_policy.py:1046-1113`, `tests/policy/test_tool_surface.py:202-243`, `tests/policy/test_diff_gate.py:775-816`. |
| `SEC-02` | `24-01` | `_is_safe_git_fetch_args` enforces strict read-only flag allowlist blocking `--upload=`, `-p`/`-P`, bundled `-af`/`-pf`/`-fu`, and `+` refspecs while keeping `git fetch origin` auto-allowed. | ✓ SATISFIED | `core.py:215-228,943-1013`; `tests/policy/test_policy.py:1115-1171`. |
| `SEC-03` | `24-01` | `_unwrap_env_wrapper` unwraps glued `-S<payload>` and recursively strips `env` flags and `KEY=VALUE` inside `-S` payloads, backported to `core.py` `[[deny]]` only. | ✓ SATISFIED | `core.py:195-214,709-834`, `codeact.py:32-38,380,437-440`; `tests/policy/test_codeact.py:1524-1559`, `tests/policy/test_policy.py:1173-1205`. |
| `SEC-04` | `24-02` | Symlink-boundary parity across `platform_io.py:refuse_symlink_under_roots`, `dispatch/attachments.py`, and `memory/memory_file.py:scan_repo`. | ✓ SATISFIED | `platform_io.py:66-103`, `dispatch/attachments.py:301-401,548-635`, `memory/memory_file.py:405-438,648-654`; `tests/test_platform_io.py:194-231`, `tests/ui/test_attachments.py:557-648`, `tests/memory/test_memory_curate.py:897-927`. |

---

## 3. STRIDE Threat Register Verification

| Threat ID | Component | Severity | Mitigation Verified on `HEAD` | Status |
|---|---|---|---|---|
| `T-24-01` | `policy/scope.py:_rule_base_dir`, `policy/core.py:_decide_read_or_search_tool`, `_decide_file_tool` | high | Exact-file allow rules return `Path(expanded)` (never `.parent`); prefix globs return `None`; fallback confinement uses `_default_scope_roots(base)` (`base`, `/tmp`) only. | ✓ MITIGATED |
| `T-24-02` | `policy/core.py:_is_safe_git_fetch_args` | high | Strict allowlist (`_FETCH_SAFE_STANDALONE_FLAGS`, `_FETCH_SAFE_VALUE_FLAGS` with `_is_positive_ascii_int`), `--` handling, and `_is_safe_git_fetch_positional` block `--upload=`, `-p`/`-P`, `-af`/`-pf`/`-fu`, `+` refspecs, `::`, `://`, and `file:`. | ✓ MITIGATED |
| `T-24-03` | `policy/codeact.py:_unwrap_env_wrapper`, `policy/core.py:_match_command_rule` | high | Glued `-S<payload>` and spaced/equals `-S` / `--split-string` split and recursively unwrap up to depth 4; shared `shell_deny_candidates` wired into both `codeact_shell` and `core.py:_match_shell_deny_rule`. | ✓ MITIGATED |
| `T-24-04` | `policy/core.py:_match_command_rule(..., is_allow=True)` | medium | Wrapper unwrapping is strictly gated on `not is_allow and tool_name == "shell"`; `[[allow]]` continues strict metachar rejection and whitespace word-boundary prefix matching on `norm`. | ✓ MITIGATED |
| `T-24-05` | `memory/memory_file.py:_ScanReader.read` | low | `_is_scan_forbidden()` invokes `refuse_symlink_under_roots(path, (root,), "repo scan file")`, preventing symlinked `.agent/` from exfiltrating external `policy.toml` into `ScanReport.outline`. | ✓ MITIGATED |
| `T-24-06` | `platform_io.py:refuse_symlink_under_roots`, `dispatch/attachments.py` | medium | `hit_stop` guards `max_ancestors=1` fallback so direct children of trusted symlinked roots pass while leaf symlinks still raise; `_walk_root_pairs` anchors `(raw_cwd, real_base)` and `(/tmp, real_tmp)` so inner workspace symlinks are still refused. | ✓ MITIGATED |
| `T-24-SC` | `uv` / PyPI dependencies | high | Zero dependencies added or changed; `uv lock --check` passed (`Resolved 143 packages in 2ms`). | ✓ MITIGATED |

---

## 4. Artifacts, Key Links & Hygiene Checks

### Modified Implementation Artifacts (3-Level Check)

| Artifact | Exists | Substantive | Wired | Details |
|---|---|---|---|---|
| `strands_code_cli/policy/scope.py` | ✓ | ✓ | ✓ | `_first_glob_index`, `_rule_base_dir`, `default_roots`, `effective_roots` imported by `core.py`, `diff_gate.py`, `policy_gate.py`, `attachments.py`. |
| `strands_code_cli/policy/core.py` | ✓ | ✓ | ✓ | `_default_scope_roots`, `_is_safe_git_fetch_args`, `shell_deny_candidates`, `_unwrap_env_wrapper`, `_unwrap_exec_wrapper`, `_match_shell_deny_rule`. |
| `strands_code_cli/policy/codeact.py` | ✓ | ✓ | ✓ | Downward import of `shell_deny_candidates` and re-exports `_unwrap_env_wrapper` / `_unwrap_exec_wrapper`; `_codeact_shell_deny_candidates` used in `codeact_shell`. |
| `strands_code_cli/platform_io.py` | ✓ | ✓ | ✓ | `_root_stop_set` and `hit_stop`-guarded `refuse_symlink_under_roots` called by `attachments.py`, `memory_file.py`, `diff_gate.py`, `policy_gate.py`, `codeact.py`. |
| `strands_code_cli/dispatch/attachments.py` | ✓ | ✓ | ✓ | `_walk_root_pairs` and `raw_cwd` threading through `prepare_turn_prompt` -> `_collect_attachments` -> `_resolve_attachment_target` -> `_refuse_token_symlinks` -> `_initial_symlink_walk_cursor`. |
| `strands_code_cli/memory/memory_file.py` | ✓ | ✓ | ✓ | `_is_scan_forbidden` delegating to `refuse_symlink_under_roots` inside `_ScanReader.read()`; `load_memory()` unchanged fail-loud via `refuse_symlink`. |

### Anti-Pattern, Debt-Marker & Repo Invariant Checks

- **Debt markers (`TBD|FIXME|XXX|TODO|HACK|PLACEHOLDER`):** `0` matches across all 6 modified implementation files (`NO_DEBT_MARKERS`).
- **Todo archival:** `.planning/todos/done/2026-11-29-fix-policy-security-bugs.md` present in `done/`, absent from `.planning/todos/pending/`.
- **Upstream boundary (`D-24`):** `git diff ee42ea2 -- strands_code_agent/` empty (exit `0`).
- **DAG & complexity gates:** `lint-imports` (`5 kept, 0 broken`), `xenon --max-absolute B` (`CC <= 10` across `strands_code_cli`, `tests`, `scripts`).

---

## 5. Live Verification Command Outputs (Executed on `HEAD` `6eacff7`)

- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q`
  → `2202 passed, 20 deselected, 1125 warnings in 69.03s (0:01:09)` (exit `0`)
- `uv run pytest tests/rig/ -q`
  → `53 passed in 1.38s` (exit `0`)
- `uv run --group dev ruff check strands_code_cli tests scripts`
  → `All checks passed!` (exit `0`)
- `uv run --group dev ruff format --check strands_code_cli tests scripts`
  → `186 files already formatted` (exit `0`)
- `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts`
  → exit `0` (`CC <= 10` across CLI, tests, and scripts)
- `uv run --group dev lint-imports`
  → `Analyzed 77 files, 305 dependencies. ... Contracts: 5 kept, 0 broken.` (exit `0`)
- `uv lock --check`
  → `Resolved 143 packages in 2ms` (exit `0`)
- `test -z "$(git diff ee42ea2 -- strands_code_agent/)"`
  → exit `0` (empty)
- Independent live Python adversarial probe (`_rule_base_dir`, `decide`, `confine`, `is_fetch_get`, `codeact_shell`, `refuse_symlink_under_roots`, `prepare_turn_prompt`, `scan_repo`, `load_memory`)
  → `LIVE_ADVERSARIAL_PROBES_PASSED` (exit `0`)

---

_Verified: 2026-11-30T06:39:25Z_
_Verifier: gsd-verifier_
