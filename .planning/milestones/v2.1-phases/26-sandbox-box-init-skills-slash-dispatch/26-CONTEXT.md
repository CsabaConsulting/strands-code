# Phase 26: Sandbox `box init`, Skills & Slash-Dispatch Hardening - Context

**Gathered:** 2026-12-01
**Status:** Ready for planning
**Requirements:** `SANDBOX-03`, `SKILL-05`, `DISP-01`
**Source Todos:** [.planning/todos/pending/2026-11-29-fix-sandbox-skills-and-dispatch-bugs.md](../../todos/pending/2026-11-29-fix-sandbox-skills-and-dispatch-bugs.md) (8 bugs: 2 HIGH, 4 MEDIUM, 2 LOW) + `25.1-CONTEXT.md` deferred `strands-box v0.3.3` CLI audit

<domain>
## Phase Boundary

Resolve all **8** verified sandbox `box init`, skills marketplace/registry, and slash-dispatch error-handling bugs in `strands_code_cli/`, horizontally backporting fail-soft `ValueError` and containment invariants across sibling paths, plus audit upstream `strands-agents/box v0.3.3` CLI/schema compatibility deferred from Phase 25.1:

1. Emit `secret.ref = "env://LITELLM_API_KEY"` when `LITELLM_API_KEY` supplies `openrouter` (without `OPENROUTER_API_KEY`) during `box init`.
2. Wire the CLI's own virtualenv (`py_bin.parent.parent`) cleanly as read-only (`read`, `site-packages` `exec`, and binary resolution before `PATH`) when targeting a separate repo with its own `.venv`.
3. Continue `PATH` fallback in `_first_non_writable_tool()` when a tool candidate inside writable `ws/.venv/bin` is rejected.
4. Catch `ValueError` fail-soft across bare `/skills marketplace`, `_skills_reload()`, `/memory revise`, `/init`, peer `loop/memory_review.py` callers, and `_dispatch_turn_input()` (`loop/core.py`) so invalid YAML/symlinks never crash `run_loop()`.
5. Parse slash-containing git refs cleanly in `parse_github_spec()` (`owner/repo@feature/foo`, `https://github.com/owner/repo@release/v1.0`) while keeping ref path validation strict.
6. Fix `SkillIndex.remove()` to remove local skills by verified `entry.path.name` rather than `entry.name`.
7. Strip `arg` before partitioning in `/memory revise` so multiple spaces between `revise` and `<section>` parse cleanly.
8. Align symlinked marketplace skill drift warning text in `memory/_lock.py` with `"remove symlink to recover"`.
9. Inspect upstream `strands-agents/box` release notes/changes up to `v0.3.3` and update `sandbox/doctor.py`, `render.py`, `box.py`, and/or `docs/` if CLI flags, helper binaries, AppArmor paths, or `box.toml`/`policy.dw` schema changed (or record verified compatibility if unchanged).

Routing setup, same-model effort, and provider endpoint fixes remain in Phase 27 (`ROUTE-04`, `ROUTE-05`, `MODEL-10`), and vSR-inspired routing enhancements remain in Phases 28–29 (`ROUTE-06`..`ROUTE-10`).
</domain>

<decisions>
## Implementation Decisions

### `D-01` (`SANDBOX-03`, Bug #1) — `openrouter` Dual-Env Egress Secret Ref
- Remove `"openrouter"` from `_STATIC_EGRESS_SPECS` in [strands_code_cli/sandbox/providers.py](../../../strands_code_cli/sandbox/providers.py#L579-L586) and replace it with a dynamic `_openrouter_egress_specs(env)` helper in `_provider_egress_entries` ([L686-L718](../../../strands_code_cli/sandbox/providers.py#L686-L718)).
- Match peer dual-env providers (`_google_egress_spec` [L653-L667](../../../strands_code_cli/sandbox/providers.py#L653-L667), `_meta_egress_spec` [L670-L683](../../../strands_code_cli/sandbox/providers.py#L670-L683), `_github_egress_specs` [L631-L650](../../../strands_code_cli/sandbox/providers.py#L631-L650)): select `"env://LITELLM_API_KEY"` when `nonempty_env("LITELLM_API_KEY", env)` and `not nonempty_env("OPENROUTER_API_KEY", env)`, else `"env://OPENROUTER_API_KEY"`.
- Keep the companion unauthenticated `EgressSpec("openrouter_models", ("openrouter.ai/api/v1/models*",))` entry intact.

### `D-02` (`SANDBOX-03`, Bugs #2 & #3) — Full Read-Only CLI Venv Wiring & Non-Writable Tool `PATH` Fallback
- Track the CLI's own virtualenv (`cli_venv_dir`, resolved from `py_bin.parent.parent` when `py_bin.parent.name == "bin"` and distinct from workspace `ws/.venv`) separately from workspace `venv_dir` in `resolve_runtime_paths()` ([strands_code_cli/sandbox/providers.py:415-420, 486-559](../../../strands_code_cli/sandbox/providers.py#L415-L559)).
- Keep `cli_venv_dir` strictly read-only (never add to `write`):
  - Include `cli_venv_dir` in `[agent.filesystem].read`.
  - Include `cli_venv_dir/lib/python*/site-packages` in `[agent.filesystem].exec` (`_python_extension_exec_dirs`).
  - Search `cli_venv_bin` alongside `venv_bin` for `strands-code` (`_resolve_cli_command`), `monty` (`_resolve_monty_binary`), and non-writable tools (`_first_non_writable_tool`) before falling back to `PATH`.
- Keep workspace tool read paths (`pytest`, `ruff`, `uv`) in [strands_code_cli/sandbox/render.py](../../../strands_code_cli/sandbox/render.py#L94-L115) scoped to `ws/.venv` (`venv_dir`) as appropriate.
- Fix `_first_non_writable_tool()` ([strands_code_cli/sandbox/providers.py:313-330](../../../strands_code_cli/sandbox/providers.py#L313-L330)) so when a candidate binary inside writable `ws/.venv/bin` is rejected (`_usable_non_writable_candidate(...) is None`), execution continues across remaining bin directories (`cli_venv_bin`) and `env_path` segments instead of early-returning `None`.

### `D-03` (`DISP-01`, Bugs #4 & #7) — Fail-Soft Slash `ValueError` Handling, Horizontal Backport & Whitespace Parsing
- Catch `ValueError` and return sanitized `"reply"` messages in every unguarded slash handler:
  - Bare `/skills marketplace` ([strands_code_cli/dispatch/skills_cmd.py:243-253](../../../strands_code_cli/dispatch/skills_cmd.py#L243-L253)) and `_skills_reload()` ([L124-L138](../../../strands_code_cli/dispatch/skills_cmd.py#L124-L138)).
  - `/memory revise` (`read_memory_section` in [strands_code_cli/dispatch/memory_cmd.py:214](../../../strands_code_cli/dispatch/memory_cmd.py#L214)) and `/init` (`load_memory` in [L230](../../../strands_code_cli/dispatch/memory_cmd.py#L230)).
- **Horizontal backport:** Audit and guard peer memory reload/revise callers in [strands_code_cli/loop/memory_review.py](../../../strands_code_cli/loop/memory_review.py#L388-L414) (`_reload_changed_memory` `L392`, `_boundary_revise_seed` `L406`) on the same `ValueError` boundary (e.g., symlinked `STRANDS.md` / `.agent/MEMORY.md`).
- **REPL safety net:** Wrap `dispatch(...)` inside `_dispatch_turn_input()` ([strands_code_cli/loop/core.py:548-566](../../../strands_code_cli/loop/core.py#L548-L566)) with `except ValueError as exc: return ("reply", sanitize_display(exc), text)` so no slash command can crash `run_loop()`.
- **Whitespace tolerance:** Strip `arg` before partitioning `<section>` and `<instruction>` in `_revise_action()` ([strands_code_cli/dispatch/memory_cmd.py:209-211](../../../strands_code_cli/dispatch/memory_cmd.py#L209-L211)) so `/memory revise  Build  keep it short` parses cleanly.

### `D-04` (`SKILL-05`, Bugs #5, #6 & #8) — Slash Git Refs, Safe `entry.path`-Based Local Skill Removal & Symlink Warning Parity
- Update `parse_github_spec()` in [strands_code_cli/memory/_github.py:140-154](../../../strands_code_cli/memory/_github.py#L140-L154) to partition `@ref` **before** splitting `owner/repo` on `/`, so `owner/repo@feature/foo` and `https://github.com/owner/repo@release/v1.0` parse cleanly while rejecting extraneous path segments before `@ref` and missing/multi-segment issues.
- Tighten `_validate_git_ref()` ([strands_code_cli/memory/_github.py:98-108](../../../strands_code_cli/memory/_github.py#L98-L108)) to reject empty refs, leading `/`, trailing `/`, and `//` alongside existing `..`, unsafe chars, `\`, `?`, `#`, and `@{` checks.
- Update `SkillIndex.remove()` in [strands_code_cli/memory/skills.py:289-291](../../../strands_code_cli/memory/skills.py#L289-L291) to derive the target folder name from `entry.path.name` **only after** verifying `entry.path is not None` and `entry.path.resolve().parent == self.skills_dir.resolve()` (refusing symlinked local skill dirs rather than targeting a wrong sibling directory), preserving all existing symlink and containment checks inside `remove_skill()` ([L305-L328](../../../strands_code_cli/memory/skills.py#L305-L328)).
- Align symlinked marketplace skill drift warning text in [strands_code_cli/memory/_lock.py:275](../../../strands_code_cli/memory/_lock.py#L275) with [_lock.py:312](../../../strands_code_cli/memory/_lock.py#L312) (`"remove symlink to recover"` instead of telling the user to run `/skills remove <key>`, which intentionally refuses symlinks).

### `D-05` (`SANDBOX-03`) — Upstream `strands-agents/box v0.3.3` Audit
- During Phase 26 planning/execution, inspect upstream `strands-agents/box` release notes/changes up to `v0.3.3` and update [strands_code_cli/sandbox/doctor.py](../../../strands_code_cli/sandbox/doctor.py), [strands_code_cli/sandbox/render.py](../../../strands_code_cli/sandbox/render.py), [strands_code_cli/sandbox/box.py](../../../strands_code_cli/sandbox/box.py), and/or `docs/` if CLI invocations, helper binary names, AppArmor paths, or `box.toml`/`policy.dw` schema keys changed (or document verified compatibility if unchanged).

### Agent's Discretion
- Helper decomposition across `sandbox/providers.py`, `dispatch/`, and `memory/`, provided every modified/added function keeps `CC <= 10` (`xenon --max-absolute B`), respects the 7-layer DAG (`lint-imports`), and satisfies restricted-module hygiene (`tests/cost/test_cost_context.py`).
</decisions>

<specifics>
## Specifics & Hygiene Gates

- Maintain `D-24`: zero modifications to `strands_code_agent/`.
- Restricted-module hygiene (`tests/cost/test_cost_context.py`): zero `os.environ` / `os.getenv` tokens and zero unnegated `"budget"`, `"enforce"`, `"quota"`, or `"halt"` substrings across `entry/main.py`, `cost/cost_context.py`, `model/`, `dispatch/`, and `loop/`.
- Reuse mandatory DRY leaves (`platform_io.has_unsafe_chars`, `platform_io.refuse_symlink`, `ui.console.sanitize_display`).
- Static & runtime CI gates: `uv run pytest`, `uv run --group dev ruff check`, `uv run --group dev ruff format --check`, `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts` (`CC <= 10`), `uv run --group dev lint-imports` (`5/5`), and `uv lock --check`.
- Archive [.planning/todos/pending/2026-11-29-fix-sandbox-skills-and-dispatch-bugs.md](../../todos/pending/2026-11-29-fix-sandbox-skills-and-dispatch-bugs.md) to `.planning/todos/done/` upon Phase 26 completion.
</specifics>

<canonical_refs>
## Canonical References

- [strands_code_cli/sandbox/providers.py](../../../strands_code_cli/sandbox/providers.py) — Egress specs, `_resolve_venv_dir`, `resolve_runtime_paths`, `_first_non_writable_tool`, `_resolve_cli_command`, `_resolve_monty_binary`
- [strands_code_cli/sandbox/render.py](../../../strands_code_cli/sandbox/render.py) — `box.toml` & `policy.dw` rendering, `_tool_read_dirs`
- [strands_code_cli/sandbox/box.py](../../../strands_code_cli/sandbox/box.py) & [strands_code_cli/sandbox/doctor.py](../../../strands_code_cli/sandbox/doctor.py) — `init_box_config`, `launch_box_run`, Strands Box binary/AppArmor diagnostics
- [strands_code_cli/dispatch/skills_cmd.py](../../../strands_code_cli/dispatch/skills_cmd.py) — `_skills_marketplace_cmd`, `_skills_reload`, `_skills_remove_cmd`
- [strands_code_cli/dispatch/memory_cmd.py](../../../strands_code_cli/dispatch/memory_cmd.py) — `_revise_action`, `_init_action`, `read_memory_section`
- [strands_code_cli/loop/core.py](../../../strands_code_cli/loop/core.py) & [strands_code_cli/loop/memory_review.py](../../../strands_code_cli/loop/memory_review.py) — `_dispatch_turn_input`, `_reload_changed_memory`, `_boundary_revise_seed`
- [strands_code_cli/memory/_github.py](../../../strands_code_cli/memory/_github.py) — `parse_github_spec`, `_validate_git_ref`, `resolve_github_commit`
- [strands_code_cli/memory/skills.py](../../../strands_code_cli/memory/skills.py) & [strands_code_cli/memory/_lock.py](../../../strands_code_cli/memory/_lock.py) — `SkillIndex.remove`, `remove_skill`, `_verify_single_skill_dir`
- [.planning/todos/pending/2026-11-29-fix-sandbox-skills-and-dispatch-bugs.md](../../todos/pending/2026-11-29-fix-sandbox-skills-and-dispatch-bugs.md) — Verified Phase 26 audit findings (8 bugs)
- [.planning/INVARIANTS.md](../../INVARIANTS.md) — Cross-cutting checklists, horizontal backport rule, `D-24`, restricted-module hygiene, and UAT adversarial pre-check rules
</canonical_refs>

<deferred>
## Deferred Ideas

- Routing setup wizard fixes, same-model routed effort live application, and custom provider `base_url`/`api_mode`/discovery alignment (`ROUTE-04`, `ROUTE-05`, `MODEL-10`, 11 bugs) — Phase 27.
- vSR-inspired declarative capabilities, modality/context pre-filtering, SAAR cache-stickiness, escalation metadata, and 1-RTT routing (`ROUTE-06`..`ROUTE-10`) — Phases 28–29.
- Upgrading `pydantic-monty` (`0.0.23 -> 1.7.0+`) — blocked until `strands-harness` lifts its pre-1.0 exact pin.
</deferred>
