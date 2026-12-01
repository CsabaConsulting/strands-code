---
phase: 26-sandbox-box-init-skills-slash-dispatch
plan: "02"
subsystem: memory-dispatch-loop
tags: [skills, github-refs, symlinks, slash-dispatch, memory-review, fail-soft]
requires:
  - 26-01
provides:
  - "Order-safe `@ref` partitioning in `parse_github_spec()`, trailing-`/` preservation for `@ref` URLs in `_extract_https_github_rel()`, and slash/segment validation in `_has_invalid_git_ref_chars()` / `_validate_git_ref()` (`D-04`)"
  - "Containment-verified local skill folder deletion via `SkillIndex._local_skill_dir_name()` and `_remove_local_entry()` so mismatched directories delete cleanly without touching unrelated sibling folders or symlinks (`D-04`)"
  - "Aligned `'remove symlink to recover'` drift warning for symlinked marketplace skill dirs in `_verify_single_skill_dir()` (`D-04`)"
  - "Fail-soft `ValueError` guards with `sanitize_display()` across bare `/skills marketplace`, `_skills_reload()`, `/memory revise`, `/init`, horizontal backports in `loop/memory_review.py` (`_reload_changed_memory`, `_boundary_revise_seed`), and `_dispatch_turn_input()` in `loop/core.py`, plus `/memory revise` whitespace trimming (`D-03`)"
  - "Archived Phase 26 audit todo at `.planning/todos/done/2026-11-29-fix-sandbox-skills-and-dispatch-bugs.md`"
affects:
  - strands_code_cli/memory/_github.py
  - strands_code_cli/memory/skills.py
  - strands_code_cli/memory/_lock.py
  - strands_code_cli/dispatch/skills_cmd.py
  - strands_code_cli/dispatch/memory_cmd.py
  - strands_code_cli/loop/memory_review.py
  - strands_code_cli/loop/core.py
  - tests/memory/test_marketplace.py
  - tests/memory/test_skills.py
  - tests/memory/test_memory_curate.py
  - tests/loop/test_loop_routing.py
  - .planning/todos/done/2026-11-29-fix-sandbox-skills-and-dispatch-bugs.md
tech-stack:
  added: []
  patterns:
    - "Pre-split `@ref` partitioning (`_clean_repo_and_ref`, `_parse_owner_repo`) before `/` segment validation so slash-containing git refs parse safely while rejecting extra repo path segments and malformed `/` refs"
    - "Containment-checked local skill removal (`_local_skill_dir_name` verifying `skills_dir.resolve()` parent match and rejecting symlinked skill dirs or `SKILL.md` symlink parents)"
    - "Uniform `ValueError` -> `sanitize_display(exc)` fail-soft reply boundary across slash handlers, peer `loop/memory_review.py` callers, and `_dispatch_turn_input()`"
key-files:
  created:
    - .planning/phases/26-sandbox-box-init-skills-slash-dispatch/26-02-SUMMARY.md
    - .planning/todos/done/2026-11-29-fix-sandbox-skills-and-dispatch-bugs.md
  modified:
    - strands_code_cli/memory/_github.py
    - strands_code_cli/memory/skills.py
    - strands_code_cli/memory/_lock.py
    - strands_code_cli/dispatch/skills_cmd.py
    - strands_code_cli/dispatch/memory_cmd.py
    - strands_code_cli/loop/memory_review.py
    - strands_code_cli/loop/core.py
    - tests/memory/test_marketplace.py
    - tests/memory/test_skills.py
    - tests/memory/test_memory_curate.py
    - tests/loop/test_loop_routing.py
decisions:
  - "Extracted `_has_invalid_git_ref_chars()`, `_parse_owner_repo()`, and `_clean_repo_and_ref()` in `strands_code_cli/memory/_github.py` to keep `_validate_git_ref()` and `parse_github_spec()` well below `xenon` `CC = 10`"
  - "Extracted `_local_skill_dir_name()` and `_remove_local_entry()` on `SkillIndex` in `strands_code_cli/memory/skills.py` (also rejecting `entry.path.parent.is_symlink()` when `entry.path` points to `SKILL.md`) while keeping `SkillIndex.remove()` within `CC <= 10`"
  - "Routed bare `/skills marketplace` in `strands_code_cli/dispatch/skills_cmd.py:_skills_marketplace_cmd()` through `_marketplace_list_sub_reply('')` inside the existing `try/except ValueError` handler"
requirements-completed:
  - SKILL-05
  - DISP-01
status: complete
completed: "2026-12-01T08:43:11Z"
---

# Phase 26 Plan 02: Skills Marketplace/Registry & Fail-Soft Slash-Dispatch Hardening

Fixed all 5 remaining Phase 26 skills (`SKILL-05`, `D-04`) and slash-dispatch (`DISP-01`, `D-03`) bugs, horizontally backported `ValueError` fail-soft guards to `loop/memory_review.py` and `loop/core.py`, archived the resolved audit todo, and verified all repository test and static CI gates.

## Summary of Changes
- **Slash GitHub Refs (`D-04`, `T-26-04`):**
  - Updated [strands_code_cli/memory/_github.py](../../../strands_code_cli/memory/_github.py): added `_has_invalid_git_ref_chars()` (rejecting unsafe chars, `..`, `\`, `?`, `#`, `@{`, leading `/`, trailing `/`, and `//`), replaced `_split_repo_and_ref()` with `_parse_owner_repo()` + `_clean_repo_and_ref()`, preserved trailing `/` on `@ref` HTTPS paths in `_extract_https_github_rel()`, and partitioned `@ref` before `/` splitting in `parse_github_spec()`.
- **Containment-Verified Local Skill Removal & Symlink Drift Warning (`D-04`, `T-26-05`):**
  - Added `_local_skill_dir_name()` and `_remove_local_entry()` on `SkillIndex` in [strands_code_cli/memory/skills.py](../../../strands_code_cli/memory/skills.py), verifying `entry.path` resolves directly under `self.skills_dir.resolve()` with symlink refusal (both `entry.path.is_symlink()`, `entry.path.parent.is_symlink()` for `SKILL.md`, and `(self.skills_dir / entry_resolved.name).is_symlink()`), and wired `SkillIndex.remove()` to call `_remove_local_entry()`.
  - Updated `_verify_single_skill_dir()` in [strands_code_cli/memory/_lock.py](../../../strands_code_cli/memory/_lock.py#L273-L276) so symlinked marketplace skill drift warnings advise `"remove symlink to recover."` instead of `/skills remove`.
- **Fail-Soft Slash Dispatch, Horizontal Backport & Whitespace Tolerance (`D-03`, `T-26-06`):**
  - Updated `_skills_reload()` and `_skills_marketplace_cmd()` in [strands_code_cli/dispatch/skills_cmd.py](../../../strands_code_cli/dispatch/skills_cmd.py) to catch `ValueError` and return sanitized replies.
  - Updated `_revise_action()` (stripping `arg` before partitioning so multiple spaces after `revise` parse cleanly, plus guarding `read_memory_section()`) and `_init_action()` (guarding `scan_repo()` and `load_memory()`) in [strands_code_cli/dispatch/memory_cmd.py](../../../strands_code_cli/dispatch/memory_cmd.py).
  - Horizontally backported `ValueError` guards to `_reload_changed_memory()` and `_boundary_revise_seed()` in [strands_code_cli/loop/memory_review.py](../../../strands_code_cli/loop/memory_review.py), and wrapped `dispatch(...)` in `_dispatch_turn_input()` in [strands_code_cli/loop/core.py](../../../strands_code_cli/loop/core.py) as a defensive REPL safety net returning `("reply", sanitize_display(exc), text)`.
- **Regression Coverage & Todo Archival:**
  - Added regression tests across [tests/memory/test_marketplace.py](../../../tests/memory/test_marketplace.py), [tests/memory/test_skills.py](../../../tests/memory/test_skills.py), [tests/memory/test_memory_curate.py](../../../tests/memory/test_memory_curate.py), and [tests/loop/test_loop_routing.py](../../../tests/loop/test_loop_routing.py).
  - Moved `.planning/todos/pending/2026-11-29-fix-sandbox-skills-and-dispatch-bugs.md` to `.planning/todos/done/2026-11-29-fix-sandbox-skills-and-dispatch-bugs.md` (`mv` in workspace; git staging/commit deferred to parent orchestrator because `.git/index.lock` is read-only inside the subagent sandbox).

## Deviations from Plan
- **Added symlinked `SKILL.md` parent check (`[Rule 2 - Security]`):** In `SkillIndex._local_skill_dir_name()` ([strands_code_cli/memory/skills.py](../../../strands_code_cli/memory/skills.py)), also rejected `entry.path.name.lower() == "skill.md" and entry.path.parent.is_symlink()` so a symlinked directory inside `skills_dir` pointing to another directory within `skills_dir` cannot steer deletion to its target.
- **Workspace `mv` instead of `git mv` for todo archival:** Used `mv` to archive the todo into `.planning/todos/done/` because `.git/index.lock` is read-only inside the subagent sandbox; the orchestrator performs the atomic git commit.

## Verification
All checks below were run after the final edit:
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q` (`2275 passed, 20 deselected`).
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/cost/test_cost_context.py tests/rig/ -q` (`153 passed` — `100 passed` in `tests/cost/test_cost_context.py`, `53 passed` in `tests/rig/` as verified individually as well).
- `uv run --group dev ruff check strands_code_cli tests scripts` (`All checks passed!`).
- `uv run --group dev ruff format --check strands_code_cli tests scripts` (`186 files already formatted`).
- `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts` (passed; `CC <= 10`).
- `uv run --group dev lint-imports` (`5 kept, 0 broken`).
- `uv lock --check` (`Resolved 143 packages in 2ms`) and `git diff ee42ea2 -- strands_code_agent/` empty (`D-24`).

## Self-Check: PASSED
