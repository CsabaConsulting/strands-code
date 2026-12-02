# Phase 24: Policy, Security & Symlink-Boundary Hardening - Context

**Gathered:** 2026-11-29
**Status:** Ready for planning
**Requirements:** `SEC-01`, `SEC-02`, `SEC-03`, `SEC-04`
**Source Todo:** [.planning/todos/pending/2026-11-29-fix-policy-security-bugs.md](../../todos/pending/2026-11-29-fix-policy-security-bugs.md)

<domain>
## Phase Boundary

Close all 6 verified policy, security, and symlink-boundary bugs from the post-`v2.0` audit (`SEC-01`..`SEC-04`) plus the horizontal backport of `env`/exec-wrapper `[[deny]]` unwrapping to `policy/core.py` (`D-03`):

1. Exact-file allow rules unlocking the entire parent directory tree (`policy/scope.py`, `policy/core.py`, `policy/diff_gate.py`, `policy/policy_gate.py`).
2. `git fetch` auto-allow gate (`is_fetch_get`) permitting local RCE via abbreviated `--upload=` prefix and missing mutating short flags `-p`/`-P`/`-af`/`-pf`/`-fu` (`policy/core.py`).
3. `codeact_shell` `[[deny]]` unwrapping bypassed via `env -S "FOO=1 curl ..."` or glued `env -Scurl ...` (`policy/codeact.py`), backported horizontally to `policy/core.py` `shell` `[[deny]]` matching.
4. Symlink-boundary asymmetry across `platform_io.py:refuse_symlink_under_roots`, `dispatch/attachments.py`, and `memory/memory_file.py:scan_repo`.

Bugs in `Phase 25`..`Phase 29` remain explicitly out of scope for Phase 24.
</domain>

<decisions>
## Implementation Decisions

### `D-01` (`SEC-01`) — Exact-File Scope & Default-Roots Fallback
- **`policy/scope.py:_rule_base_dir(pattern)`:**
  - If `pattern` contains **no** glob chars (`*`, `?`, `[`), return `Path(expanded)` itself (never `.parent`), so exact-file allow rules admit only that canonical file (and exact-dir allow rules admit that directory subtree).
  - If `pattern` contains glob chars and `head` does **not** end with `"/"` (filename-prefix globs such as `/home/u/notes*` or `/tmp*`), return `None` instead of promoting `Path(head).parent` (note: keep `"Path(\"/\") not in roots"` invariant intact).
  - If `pattern` contains glob chars and `head` **does** end with `"/"` (directory-rooted globs such as `/opt/granted/*.md`, `~/notes/**`, `<tmp>/extra/*`), return `Path(head)` (preserving `effective_roots()` for `diff_gate`/`attachments` confinement).
  - Continue rejecting `Path("/")` after `realpath`.
- **`policy/core.py` fallback confinement (`_decide_read_or_search_tool` & `_decide_file_tool`):**
  - Confine `_decide_read_or_search_tool()` (`L934-955`) and `_decide_file_tool()` (`L903-918`) fallback verdicts strictly to default roots `(base, Path("/tmp"))` (canonicalized via `realpath`), **not** `effective_roots(base, policy, ...)`.
  - `_check_allow_rules()` (`L1210`) runs *before* `_decide_fallback()`, so every path matching an allow rule has already been admitted (or downgraded to `Prompt` if sensitive/protected); siblings that miss `_check_allow_rules()` (such as `~/.kube/config` alongside `~/notes.txt` or `~/notes/*.md`) will no longer bypass prompting.

### `D-02` (`SEC-02`) — Strict Safe-Flag Allowlist for `git fetch`
- Replace the `_FETCH_DISALLOWED_GIT_FLAGS` denylist in `strands_code_cli/policy/core.py:_is_safe_git_fetch_args()` with a **strict read-only safe-flag allowlist**:
  - **Exact standalone flags only** (no abbreviated prefixes, no bundled short flags): `--dry-run`, `-q`, `--quiet`, `-v`, `--verbose`, `--tags`, `--no-tags`, `--all`, `--no-recurse-submodules`.
  - **Exact value flags with positive integer values only** (`isdigit()` and `int(val) > 0`): `--depth=<N>`, `--depth <N>`, `--jobs=<N>`, `--jobs <N>`.
  - Optional `--` end-of-options separator followed only by safe positional tokens.
  - **Safe positional tokens (remote/ref):** must not start with `"-"` or `"+"` (force-update refspec), must not contain `"::"` (remote helpers such as `ext::`/`fd::`), must not start with `"file:"` (case-insensitive), and must not contain `"://"` (arbitrary URL fetches).
  - Any other `git fetch` invocation falls through to `Prompt` (never auto-`Deny`).

### `D-03` (`SEC-03`) — `env -S` Unwrapping & Horizontal Backport to `policy/core.py`
- **`policy/codeact.py` `_unwrap_env_wrapper()`:**
  - Handle glued `-S<payload>` (`tok.startswith("-S") and len(tok) > 2`), `-S <payload>`, `--split-string <payload>`, and `--split-string=<payload>`.
  - Recursively re-parse `["env", *split_tokens]` up to a bounded depth (e.g., 4) so inline `env` flags (`-i`, `-u VAR`, `-C dir`, `--`) and `KEY=VALUE` assignments inside `-S` payloads are stripped cleanly before evaluating inner commands.
- **Horizontal backport (`policy/core.py`):**
  - Extract/host the shared exec-wrapper deny-candidate unwrapper cleanly in `policy/core.py` (or keep `policy/codeact.py` importing downward from `policy/core.py` — zero circular imports) and use it inside `policy/core.py:_match_command_rule(..., is_allow=False)` for `shell` **`[[deny]]` rules ONLY** (never widen `is_allow=True`).

### `D-04` (`SEC-04`) — Symlink-Boundary Symmetry & DRY `refuse_symlink_under_roots`
- **`strands_code_cli/platform_io.py:refuse_symlink_under_roots()`:**
  - Track `hit_stop = True` when `cur in stop` breaks out of the ancestor loop.
  - Only run the fallback `refuse_symlink(target, label, max_ancestors=1)` when `not checked_parent and not hit_stop`, so direct children of an explicitly trusted symlinked workspace root are admitted while leaf `target.is_symlink()` continues raising `ValueError`.
- **`strands_code_cli/dispatch/attachments.py`:**
  - Pass raw un-resolved `cwd` and `Path("/tmp")` alongside canonical `roots` into `_initial_symlink_walk_cursor()` / `_refuse_token_symlinks()` (matching `policy/codeact.py:177-190` `_raw_walk_start`), so absolute `@<sym_cwd>/file` and macOS `@/tmp/file` start symlink walking beneath the trusted root instead of failing on the workspace/system symlink itself.
- **`strands_code_cli/memory/memory_file.py:_ScanReader.read()`:**
  - Reuse `platform_io.refuse_symlink_under_roots(path, (self._root,), "repo scan file")` and catch `ValueError` → `return None`, silently skipping symlinked leaves AND intermediate symlinked directories (e.g. `.agent/`) during `scan_repo()`, while `load_memory()` stays fail-loud.

### Agent's Discretion
- Exact helper naming and module decomposition within `policy/core.py`, `policy/codeact.py`, `policy/scope.py`, `platform_io.py`, `dispatch/attachments.py`, and `memory/memory_file.py` as long as `xenon --max-absolute B` (`CC <= 10`) and all 5 `import-linter` contracts remain green.
</decisions>

<specifics>
## Specifics & Hygiene Gates

- Maintain `D-24`: zero modifications to `strands_code_agent/`.
- Inline quality gates: `uv run --group dev ruff check`, `uv run --group dev ruff format --check`, `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts` (`CC <= 10`), `uv run --group dev lint-imports` (`5/5`), and `tests/cost/test_cost_context.py` restricted-module hygiene.
- Existing `tests/policy/` and `tests/ui/test_attachments.py` contracts on `/opt/granted/*.md`, `~/notes/**`, `<tmp>/extra/*`, `/tmp*`, and plain `git fetch origin` remain preserved under `D-01` and `D-02`.
- On phase completion, archive `.planning/todos/pending/2026-11-29-fix-policy-security-bugs.md` to `.planning/todos/done/` and update `STATE.md`.
</specifics>

<canonical_refs>
## Canonical References

- `.planning/todos/pending/2026-11-29-fix-policy-security-bugs.md` — Detailed bug triggers & `file:line` anchors for all 6 findings
- `.planning/INVARIANTS.md` & `GEMINI.md` — Horizontal Backport Rule, Protected Path Checklist (§ 3C), and static CI gates (§ 4)
- `strands_code_cli/policy/scope.py` — `_rule_base_dir`, `_rule_root_dir`, `effective_roots`, `confine`
- `strands_code_cli/policy/core.py` — `_is_safe_git_fetch_args`, `is_fetch_get`, `_match_command_rule`, `_decide_file_tool`, `_decide_read_or_search_tool`, `_check_allow_rules`
- `strands_code_cli/policy/codeact.py` — `_raw_walk_start`, `_unwrap_env_wrapper`, `_codeact_shell_deny_candidates`
- `strands_code_cli/policy/diff_gate.py` & `strands_code_cli/policy/policy_gate.py` — Caller parity for `effective_roots` & `_derive_path_rule`
- `strands_code_cli/platform_io.py` — `refuse_symlink`, `refuse_symlink_under_roots`
- `strands_code_cli/dispatch/attachments.py` — `_initial_symlink_walk_cursor`, `_refuse_token_symlinks`, `prepare_turn_prompt`
- `strands_code_cli/memory/memory_file.py` — `_ScanReader.read`, `_scan_policy`, `scan_repo`
</canonical_refs>

<deferred>
## Deferred Ideas

- Remaining `v2.1` stabilization & smart-routing phases (`Phases 25–29`: REPL/subagent/history/cost/session, sandbox/skills/dispatch, `/route setup`/same-model effort/endpoints, declarative capabilities & vSR pre-filtering, SAAR/escalation/1-RTT routing).
</deferred>

---

*Phase: 24-policy-security-symlink-hardening*
*Context gathered: 2026-11-29*
