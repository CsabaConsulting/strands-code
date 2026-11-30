---
created: 2026-11-29T17:04:00-08:00
title: Fix policy, security, and symlink-boundary bugs (6 findings)
area: policy
priority: high
source: full-codebase-audit (2026-11-29)
files:
  - strands_code_cli/policy/scope.py
  - strands_code_cli/policy/core.py
  - strands_code_cli/policy/policy_gate.py
  - strands_code_cli/policy/diff_gate.py
  - strands_code_cli/policy/codeact.py
  - strands_code_cli/platform_io.py
  - strands_code_cli/dispatch/attachments.py
  - strands_code_cli/memory/memory_file.py
---

## Overview

Six policy, security, and symlink-boundary bugs discovered during the full `strands_code_cli/` audit (3 HIGH, 2 MEDIUM, 1 LOW).

---

### 1. [HIGH] Single-file `read` allow rule unlocks the entire parent directory tree (and widens `write`/`edit` confinement)

- **Locations:**
  - `strands_code_cli/policy/scope.py:61-78` (`_rule_base_dir`)
  - `strands_code_cli/policy/core.py:903-918` (`_decide_file_tool`), `:934-955` (`_decide_read_or_search_tool`)
  - `strands_code_cli/policy/policy_gate.py:326-340` (`_derive_path_rule`)
  - `strands_code_cli/policy/diff_gate.py:337,365`
- **Trigger / Repro:**
  1. Agent calls `read(path="~/notes.txt")`; user picks `always` at the prompt. `_derive_path_rule()` writes `[[allow]] tool = "read", path = "/home/<user>/notes.txt"`.
  2. Agent then calls `read(path="/home/<user>/.kube/config")` or `read(path="/home/<user>/other-repo/secret.py")`.
  3. Live repro: `PolicyConfig(allow=[Rule(tool="read", path=str(Path.home() / "notes.txt"))])` -> `effective_roots(cwd, policy, tool_name="read")` includes `Path.home()` -> `decide("read", {"path": str(Path.home() / ".kube/config")}, policy, cwd=cwd)` returns `Allow()`.
- **Actual vs Expected:**
  - **Actual:** `_rule_base_dir("/home/<user>/notes.txt")` sees `head.endswith("/") == False` and returns `Path(head).parent` (`/home/<user>`). When a later non-matching `read` misses `_check_allow_rules()` and falls into `_decide_read_or_search_tool()`, `effective_roots()` includes the entire parent directory `/home/<user>`, granting unprompted `Allow()` for every sibling file and subdirectory (`.kube/config`, `.netrc`, `.bash_history`, sibling repos). Single-file `write`/`edit` allow rules similarly widen `_decide_file_tool()` and `diff_gate` confinement to the entire parent directory.
  - **Expected:** Exact-file allow rules (and filename-prefix globs without directory wildcards) must not promote their parent directory into an unprompted allowed root for unrelated paths.

---

### 2. [HIGH] `git fetch` auto-allow gate (`is_fetch_get`) allows local command execution via abbreviated `--upload=` and misses mutating short flags

- **Locations:**
  - `strands_code_cli/policy/core.py:195-207` (`_FETCH_DISALLOWED_GIT_FLAGS`)
  - `strands_code_cli/policy/core.py:812-841` (`_is_safe_git_fetch_args`, `is_fetch_get`)
- **Trigger / Repro:**
  1. `decide("shell", {"command": "git fetch --upload=id --dry-run ."}, PolicyConfig())` returns `Allow()` with zero user prompt.
  2. Live repro with `git`: `git fetch --upload="sh -c 'echo EXECUTED >&2; exit 1'" --dry-run .` executes the command (`git`'s `parse-options` accepts unambiguous long-option prefixes such as `--upload=` for `--upload-pack=`).
  3. Also `is_fetch_get("git fetch -p")`, `is_fetch_get("git fetch -P")`, `is_fetch_get("git fetch -af")`, `is_fetch_get("git fetch -pf")`, and `is_fetch_get("git fetch -fu")` all return `True` (`Allow()`).
- **Actual vs Expected:**
  - **Actual:** `_is_safe_git_fetch_args` only checks exact `low == f or low.startswith(f + "=")` against a denylist that omits `-p` (`--prune`), `-P` (`--prune-tags`), bundled short flags (`-af`, `-pf`, `-fu`), and git's abbreviated long flags (`--upload=`, `--for`, `--pru`, `--upd`, `--rec`).
  - **Expected:** Reject abbreviated/unknown flags (or use a strict safe-flag allowlist) and parse short-flag aliases/bundling like `_curl_short_flags_unsafe` does.

---

### 3. [HIGH] `codeact_shell` `[[deny]]` unwrapping bypassed via `env -S` with inline env vars or glued `-S<payload>`

- **Locations:**
  - `strands_code_cli/policy/codeact.py:403-423` (`_unwrap_env_wrapper`)
  - `strands_code_cli/policy/codeact.py:448-468` (`_codeact_shell_deny_candidates`)
  - `strands_code_cli/policy/codeact.py:525-528` (`codeact_shell`)
- **Trigger / Repro:**
  1. Policy defines `[[deny]] tool = "shell", command = "curl"`.
  2. CodeAct script runs `shell(["env", "-S", "FOO=1 curl https://evil.com"])` or `shell(["env", "-Scurl https://evil.com"])`.
- **Actual vs Expected:**
  - **Actual:** GNU `env` executes both forms (`env -S 'FOO=1 ...'` and `env '-S...'`). In case 1, `_unwrap_env_wrapper` returns `["FOO=1", "curl", ...]` and the outer loop stops because `head_base == "FOO=1"` is not `"env"` (never stripping `VAR=val` or flags inside the `-S` payload). In case 2, `tok.startswith("-")` swallows glued `-S<payload>` instead of unwrapping it like `--split-string=<payload>`. Neither candidate starts with `curl`.
  - **Expected:** Unwrap glued `-S<payload>` and continue stripping `env` flags and `KEY=VALUE` assignments after splitting `-S`.

---

### 4. [MEDIUM] `refuse_symlink_under_roots` falsely refuses direct children of a symlinked workspace root while permitting deeper descendants

- **Locations:**
  - `strands_code_cli/platform_io.py:66-95` (`refuse_symlink_under_roots`)
  - Callers: `dispatch/attachments.py:92,378`, `policy/diff_gate.py:402`, `policy/policy_gate.py:453,471`, `policy/codeact.py:256`
- **Trigger / Repro:** Launch in a symlinked workspace (`sym_root -> real_root`, or macOS `/var/...` symlinked root). Reference a top-level file (`sym_root/README.md`) vs a nested file (`sym_root/sub/b.txt`).
- **Actual vs Expected:**
  - **Actual:** For `sym_root/sub/b.txt`, `cur = sym_root/sub` sets `checked_parent = True` before hitting `sym_root in stop` -> allowed. For `sym_root/README.md`, `cur = target.parent = sym_root` hits `cur in stop` on iteration 0 with `checked_parent = False`, so line 94 falls back to `refuse_symlink(target, label, max_ancestors=1)` ignoring `stop` and raising `ValueError: Refusing symlink parent: .../sym_root`.
  - **Expected:** Once `cur in stop` is reached, do not call `refuse_symlink(..., max_ancestors=1)` on the already-trusted root itself.

---

### 5. [MEDIUM] Absolute `@<path>` inside a symlinked workspace `cwd` (or `/tmp` on macOS) is falsely rejected as a symlink attack

- **Locations:**
  - `strands_code_cli/dispatch/attachments.py:301-328` (`_initial_symlink_walk_cursor`, `_refuse_token_symlinks`), `:530,600` (`prepare_turn_prompt`)
  - `strands_code_cli/policy/scope.py:114-123` (`effective_roots`)
  - Contrast: `strands_code_cli/policy/codeact.py:177-190` (`_raw_walk_start`)
- **Trigger / Repro:** Create `real_ws/hello.txt` and symlink `sym_ws -> real_ws`. Run `prepare_turn_prompt(f"read @{sym_ws}/hello.txt", ..., cwd=sym_ws)` (or `@/tmp/file.txt` on macOS where `/tmp -> /private/tmp`).
- **Actual vs Expected:**
  - **Actual:** `prepare_turn_prompt` passes already-`realpath`-resolved `real_base` and `effective_roots`. `attachments.py:307` runs `Path(os.path.normpath(str(root)))` on an already-resolved root (no-op). Neither `sym_ws` nor raw `/tmp` matches `roots`, so traversal starts at `/`, hits `.is_symlink()`, and aborts the turn with `Refusing symlink in @file attachment`.
  - **Expected:** Paths anchored at the un-resolved `cwd` or `/tmp` should start symlink traversal beneath that root (matching `codeact.py:_raw_walk_start`), only refusing symlinks inside the workspace/`/tmp`.

---

### 6. [LOW] `scan_repo()` follows a symlinked `.agent/` directory when reading `.agent/policy.toml`

- **Locations:**
  - `strands_code_cli/memory/memory_file.py:422` (`_ScanReader.read`), `:633-639` (`_scan_policy`)
- **Trigger / Repro:** Create a repo where `.agent` is a symlink to an external directory containing `policy.toml` (e.g., `~/.config/strands-code`), then call `scan_repo(repo, "shallow")`.
- **Actual vs Expected:**
  - **Actual:** `_ScanReader.read()` only checks `path.is_symlink()` on the leaf file (`policy.toml`), not on intermediate `.agent`, so `rep.sources_read` includes `".agent/policy.toml"` and external contents appear in `rep.outline`.
  - **Expected:** Check `refuse_symlink` / intermediate symlink on `.agent/` before reading `.agent/policy.toml` (and align with `load_memory()`).

---

## Verification Plan

- Add unit regression tests in `tests/policy/` (`test_scope.py`, `test_policy.py`, `test_codeact.py`), `tests/test_platform_io.py`, `tests/dispatch/test_attachments.py`, and `tests/memory/test_memory_file.py` covering every trigger above.
- Run `uv run pytest tests/policy/ tests/test_platform_io.py tests/dispatch/ tests/memory/` plus `ruff`, `xenon`, and `lint-imports`.
