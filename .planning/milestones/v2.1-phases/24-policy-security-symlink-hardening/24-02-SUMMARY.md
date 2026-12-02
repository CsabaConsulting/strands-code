---
phase: 24-policy-security-symlink-hardening
plan: "02"
subsystem: policy-symlink
tags: [security, symlinks, platform_io, attachments, memory, scan_repo, nyquist]
requires:
  - phase: 24-policy-security-symlink-hardening
    provides: "Exact-file scope, git fetch allowlist, and env -S deny unwrapping (24-01)"
provides:
  - "`_root_stop_set` helper + `hit_stop`-guarded `refuse_symlink_under_roots` in `strands_code_cli/platform_io.py` (`SEC-04`/`D-04`)"
  - "`_walk_root_pairs` raw-`cwd`/`/tmp` cursor anchoring across `prepare_turn_prompt` -> `_collect_attachments` -> `_resolve_attachment_target` -> `_refuse_token_symlinks` -> `_initial_symlink_walk_cursor` in `strands_code_cli/dispatch/attachments.py` (`SEC-04`/`D-04`)"
  - "`_is_scan_forbidden` delegating to `refuse_symlink_under_roots` inside `_ScanReader.read()` in `strands_code_cli/memory/memory_file.py` (`SEC-04`/`D-04`)"
  - "Archived Phase 24 todo `.planning/todos/done/2026-11-29-fix-policy-security-bugs.md`, updated `STATE.md`, and `nyquist_compliant: true` `24-VALIDATION.md`"
affects:
  - strands_code_cli/platform_io.py
  - strands_code_cli/dispatch/attachments.py
  - strands_code_cli/memory/memory_file.py
  - tests/test_platform_io.py
  - tests/ui/test_attachments.py
  - tests/memory/test_memory_curate.py
  - .planning/todos/done/2026-11-29-fix-policy-security-bugs.md
  - .planning/STATE.md
  - .planning/phases/24-policy-security-symlink-hardening/24-VALIDATION.md
tech-stack:
  added: []
  patterns:
    - "`refuse_symlink_under_roots` skips `refuse_symlink(max_ancestors=1)` fallback when `cur in stop` (`hit_stop=True`), admitting direct children of explicitly trusted symlinked roots while rejecting symlinked leaves"
    - "`_walk_root_pairs` anchors absolute `@file` symlink walking on `(raw_cwd, real_base)` and `(/tmp, real_tmp)` before canonical `roots`, matching `codeact.py:_raw_walk_start`"
    - "`_ScanReader.read` checks `refuse_symlink_under_roots(path, (self._root,), 'repo scan file')` via `_is_scan_forbidden`, skipping symlinked `.agent/` dirs silently during `scan_repo()` while `load_memory()` remains fail-loud"
key-files:
  created:
    - .planning/phases/24-policy-security-symlink-hardening/24-02-SUMMARY.md
    - .planning/todos/done/2026-11-29-fix-policy-security-bugs.md
  modified:
    - strands_code_cli/platform_io.py
    - strands_code_cli/dispatch/attachments.py
    - strands_code_cli/memory/memory_file.py
    - tests/test_platform_io.py
    - tests/ui/test_attachments.py
    - tests/memory/test_memory_curate.py
    - .planning/STATE.md
    - .planning/phases/24-policy-security-symlink-hardening/24-VALIDATION.md
decisions:
  - "Extracted `_root_stop_set` in `platform_io.py`, `_walk_root_pairs` in `dispatch/attachments.py`, and `_is_scan_forbidden` in `memory/memory_file.py` so no `B (10)` function (`prepare_turn_prompt`, `_resolve_attachment_target`) gained conditional branches and `_ScanReader.read` dropped to `B (9)`"
  - "Tested macOS `/tmp -> /private/tmp` symlink behavior hermetically in `test_sec04_mocked_symlinked_tmp_attachment` via monkeypatched `os.path.realpath` and `Path.is_symlink`"
requirements-completed:
  - SEC-04
status: complete
metrics:
  tasks: 2
  commits: 0
  plan_head_before: def4ef216e0a84575ba1449560739b7fdd8996e4
  completed: "2026-11-30T06:35:17Z"
---

# Phase 24 Plan 02: Symlink-Boundary Parity, Todo Archival & Full CI Verification Summary

**Closed all 3 remaining symlink-boundary bugs (`SEC-04`/`D-04`) across `platform_io.py`, `dispatch/attachments.py`, and `memory/memory_file.py` via strict RED -> GREEN TDD, archived the Phase 24 todo, updated `STATE.md` and `24-VALIDATION.md`, and verified every test, rig, lint, format, complexity, import-linter, lockfile, and `D-24` gate.**

## Tasks Executed

### Task 1 (`tracer`, TDD): Symlink-boundary parity across `platform_io.py`, `dispatch/attachments.py`, and `memory/memory_file.py` (`SEC-04`, `D-04`)
- **RED:** Added failing regression tests:
  - `tests/test_platform_io.py`: `test_refuse_symlink_under_roots_direct_child_of_symlinked_root` (direct child of `sym_root`, symlinked leaf, symlinked intermediate dir, and `/` fallback spy).
  - `tests/ui/test_attachments.py`: `test_sec04_symlinked_cwd_attachments_vs_inner_symlinks` (`@{sym_ws}/hello.txt` vs `@{sym_ws}/sub_link` & `@dlink/../real.txt`) and `test_sec04_mocked_symlinked_tmp_attachment` (hermetic `/tmp -> private_tmp` simulation + inner symlink refusal).
  - `tests/memory/test_memory_curate.py`: `test_scan_skips_symlinked_agent_dir_and_allows_symlinked_workspace_root` (shallow + deep `scan_repo(sym_repo, ...)` reads `README.md`, skips `.agent/policy.toml` across symlinked `.agent/`, skips symlinked sources, while `load_memory()` remains fail-loud).
  - Confirmed all 4 new tests failed before implementation (`135 passed, 4 failed`).
- **GREEN:**
  - `strands_code_cli/platform_io.py`: Extracted `_root_stop_set(roots)` and updated `refuse_symlink_under_roots()` to track `hit_stop = True` on `cur in stop`, guarding the `refuse_symlink(target, label, max_ancestors=1)` fallback with `if not checked_parent and not hit_stop` (`CC` dropped `9 -> 8`).
  - `strands_code_cli/dispatch/attachments.py`: Extracted `_walk_root_pairs(real_base, roots, raw_cwd)` anchoring `(raw_cwd, real_base)` and `(Path("/tmp"), Path(os.path.realpath("/tmp")))` ahead of canonical `roots`; updated `_initial_symlink_walk_cursor()` and threaded `raw_cwd` through `_refuse_token_symlinks`, `_resolve_attachment_target`, `_collect_attachments`, and `prepare_turn_prompt` with zero branches added to `B (10)` functions.
  - `strands_code_cli/memory/memory_file.py`: Imported `refuse_symlink_under_roots` and extracted `_is_scan_forbidden(path, root)` replacing `path.is_symlink() or _looks_key_shaped(path)` in `_ScanReader.read()` (`CC` dropped `10 -> 9`).
  - Verified targeted suite: `139 passed in 3.32s` and `xenon --max-absolute B` clean.

### Task 2 (`auto`): Todo archival, `STATE.md` / `24-VALIDATION.md` update, and full CI suite
- Moved `.planning/todos/pending/2026-11-29-fix-policy-security-bugs.md` to `.planning/todos/done/2026-11-29-fix-policy-security-bugs.md`.
- Removed the archived Phase 24 todo bullet from `### Pending Todos` in `.planning/STATE.md` (preserving all remaining todos and upstream bridge bullets) and logged the Phase 24 summary decision under `### Decisions`.
- Updated `.planning/phases/24-policy-security-symlink-hardening/24-VALIDATION.md` rows `24-01-T1..T3` and `24-02-T1..T2` to `✅ green` and marked `nyquist_compliant: true` and `status: complete`.

## Deviations from Plan

### Sandbox Commit & Move Constraint
- `git commit` and `git mv` cannot run inside the sandbox because `.git/index.lock` is on a read-only filesystem. Archived the todo with `mkdir -p .planning/todos/done && mv ...` and left all verified edits cleanly in the working tree for orchestrator commit.

## Verification Outputs

Executed after the final code edit (`24-02-T1` + `24-02-T2` full CI sweep):
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/test_platform_io.py tests/ui/test_attachments.py tests/memory/test_memory_curate.py tests/memory/test_memory_file.py -q` -> `139 passed in 3.32s`
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q` -> `2202 passed, 20 deselected, 1125 warnings in 69.37s (0:01:09)`
- `uv run pytest tests/rig/ -q` -> `53 passed in 0.25s`
- `uv run --group dev ruff check strands_code_cli tests scripts` -> `All checks passed!`
- `uv run --group dev ruff format --check strands_code_cli tests scripts` -> `186 files already formatted`
- `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts` -> exited `0` (`CC <= 10`)
- `uv run --group dev lint-imports` -> `Analyzed 77 files, 305 dependencies. ... Contracts: 5 kept, 0 broken.`
- `uv lock --check` -> `Resolved 143 packages in 2ms` (exited `0`)
- `test -z "$(git diff ee42ea2 -- strands_code_agent/)"` -> exited `0` (`D-24` preserved)

## Self-Check: PASSED
- All source, test, todo-archive, `STATE.md`, `24-VALIDATION.md`, and `24-02-SUMMARY.md` files verified on disk.
- Full test suite (`2202 passed`), rig suite (`53 passed`), and all static CI gates verified green after final code edit.
