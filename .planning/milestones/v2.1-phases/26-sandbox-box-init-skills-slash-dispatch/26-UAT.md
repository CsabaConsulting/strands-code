---
status: complete
phase: 26-sandbox-box-init-skills-slash-dispatch
source:
  - 26-01-SUMMARY.md
  - 26-02-SUMMARY.md
started: 2026-12-01T16:04:00Z
updated: 2026-12-01T18:35:00Z
completed: 2026-12-01
head: c666098
passed: 4
failed: 0
skipped: 0
total: 4
---

## Current Test

[testing complete]

## Tests

### 1. Dynamic `openrouter` `LITELLM_API_KEY` Egress & `strands-agents/box v0.3.3` Parity (`SANDBOX-03`, `D-01`, `D-05`)
expected: `init_box_config()` emits `secret.ref = "env://LITELLM_API_KEY"` when `LITELLM_API_KEY` supplies `openrouter` (without `OPENROUTER_API_KEY`), prefers `env://OPENROUTER_API_KEY` when both are set, keeps `openrouter_models` policy-only in `policy.dw`, never serializes raw key values, and keeps all emitted egress hostnames canonical lowercase without trailing dots or ports (`strands-agents/box v0.3.3` `#553` parity).
result: pass
evidence: Passed on HEAD `c666098` (live `init_box_config()` with `LITELLM_API_KEY` only emitted `providers=('openrouter',)` and `egress.openrouter.secret.ref = "env://LITELLM_API_KEY"`; dual-key preferred `"env://OPENROUTER_API_KEY"`; `openrouter_models` omitted from `box.toml` and permitted in `policy.dw`; all `37` host clauses across `CORE_PROVIDERS` + `OPTIONAL_PROFILES` verified canonical lowercase without trailing `.` or `:port`; `tests/sandbox/test_box.py` green).

### 2. Cross-Repo Read-Only CLI Venv & `_first_non_writable_tool` `PATH` Fallback (`SANDBOX-03`, `D-02`)
expected: Cross-repo `init_box_config()` on a workspace with writable `ws/.venv/` keeps the CLI's own `uv`-symlinked `cli_venv` strictly read-only (`read`, `site-packages` `exec`, `agent.command`, `monty`, `PATH`, and `[tool.<name>.filesystem].read` for `cli_venv` tools, never in `write`), skips writable `ws/.venv/bin` tools in `_first_non_writable_tool()` to continue searching `cli_venv/bin` and `PATH`, sets `cli_venv_dir = None` when single-repo, and refuses `/usr/bin/python3` (`_REFUSED_ROOTS`).
result: pass
evidence: Passed on HEAD `c666098` (live `uv`-symlinked cross-repo `init_box_config()` resolved `agent.command` to `cli_venv/bin/strands-code`, included `cli_venv` in `agent.filesystem.read` and `[tool.{pytest,ruff,uv}.filesystem].read` while excluding from `write`, put `cli_venv/bin/monty` and `cli_venv/lib/python3.12/site-packages` in `exec`, prepended `cli_venv/bin` to `agent.env.PATH`, skipped writable `ws/.venv/bin/ruff` to resolve `opt_bin/ruff` on `PATH`, set `cli_venv_dir = None` for same-venv `ws/.venv/bin/python`, and refused `/usr/bin/python3`).

### 3. Slash GitHub Refs, `entry.path`-Verified Local Skill Removal & Symlink Drift Warning (`SKILL-05`, `D-04`)
expected: `parse_github_spec()` accepts slash-containing refs (`owner/repo@feature/foo`, `https://github.com/owner/repo@release/v1.0`) while rejecting empty, leading/trailing `/`, `//`, single-dot `.` segments, `..`, and extra pre-`@` path segments; `SkillIndex.remove()` deletes mismatched local skill folders by containment-verified `entry.path.name` without touching unrelated sibling folders or following symlinks; `memory/_lock.py` symlinked marketplace skill drift warning advises `"remove symlink to recover."`.
result: pass
evidence: Passed on HEAD `c666098` (`parse_github_spec('owner/repo@feature/foo') == ('owner', 'repo', 'feature/foo')`; `owner/repo@`, `@/foo`, `@foo/`, `@foo//bar`, `@.`, `@./foo`, `@feature/.`, `@feature/./foo`, `@a..b`, `owner/repo/extra@main`, `https://github.com/owner/repo@feature/foo/` all raised `ValueError`; `/skills remove greet-me` deleted `my_custom_folder/` while preserving sibling `greet-me/README.txt`; symlinked local skill `.agent/skills/ext-link` refused cleanly leaving target intact; `verify_installed_marketplace_skills()` emitted `"Skipped symlinked marketplace skill 'acme:bad' — remove symlink to recover."`).

### 4. Fail-Soft Slash-Dispatch `ValueError` Handling & `/memory revise` Whitespace Tolerance (`DISP-01`, `D-03`)
expected: Bare `/skills marketplace`, `_skills_reload()`, `/memory revise`, `/init`, peer `loop/memory_review.py` callers (`_reload_changed_memory`, `_boundary_revise_seed`), and `_dispatch_turn_input()` in `loop/core.py` catch `ValueError` fail-soft and return ANSI-stripped `"reply"` messages via `sanitize_display()` without crashing `run_loop()`, while `/memory revise   Build   keep it concise` trims extra whitespace and arms cleanly.
result: pass
evidence: Passed on HEAD `c666098` (bare `/skills marketplace` on ANSI-laced malformed `marketplaces.yaml` -> `("reply", "Malformed marketplaces registry: ...")` with `no_ansi=True`; `/skills reload` on symlinked `.agent/skills` -> `("reply", "Skills reload failed: ...")`; `/memory revise   Build   keep it concise` armed `Build` / `keep it concise`; symlinked `.agent/MEMORY.md` and `STRANDS.md` returned sanitized `"reply"` errors on `/memory revise` and `/init`; `_boundary_revise_seed()` degraded to `'draft body'`; `_dispatch_turn_input()` stripped `\x1b[31m` on injected `ValueError`).

## Summary

total: 4
passed: 4
issues: 0
pending: 0
skipped: 0

## Gaps

- Resolved pre-UAT via `c666098` (`strands_code_cli/sandbox/render.py:105`, `strands_code_cli/memory/_github.py:98-107`, `tests/sandbox/test_box.py:1916-1968`, `tests/memory/test_marketplace.py:181-190`) after the Adversarial Pre-Check Loop caught:
  1. Cross-repo `[tool.{pytest,ruff,uv}.filesystem].read` omitting `cli_venv_dir` under realistic `uv`-symlinked Python (`_tool_read_dirs()` now includes `runtime.get("cli_venv_dir")` read-only).
  2. `parse_github_spec()` accepting single-dot `.` git ref segments that `httpx.URL` RFC-3986 normalization rewrites (`_has_invalid_git_ref_chars()` now rejects `seg in ("", ".")` across `ref.split("/")`).
