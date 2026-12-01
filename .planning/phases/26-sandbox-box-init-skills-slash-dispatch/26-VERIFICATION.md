---
phase: 26-sandbox-box-init-skills-slash-dispatch
verified: 2026-12-01T12:46:00Z
head: 39472fa
status: passed
score: 3/3
requirements_verified:
  - SANDBOX-03
  - SKILL-05
  - DISP-01
behavior_unverified: 0
---

# Phase 26 Verification Report (`SANDBOX-03`, `SKILL-05`, `DISP-01`)

**Phase Goal:** Fix Strands Box config generation for `LITELLM_API_KEY`, cross-repo CLI virtualenvs, and writable `.venv` tool fallbacks, resolve skill ref/removal mismatches, and prevent uncaught `ValueError` crashes in slash dispatch.
**Verified on `HEAD`:** `39472fa` (`26-01`: `9293d76`, `26-02`: `39472fa`)
**Status:** **PASSED (`3/3` Success Criteria, `3/3` Requirements, `5/5` Locked Decisions, `8/8` Bugs, `6/6` Threat Mitigations)**

---

## 1. Roadmap Success Criteria Verification

| # | Success Criterion | Status | Codebase & Live Verification Evidence |
|---|---|---|---|
| 1 | `init_box_config` emits `secret.ref = "env://LITELLM_API_KEY"` when `LITELLM_API_KEY` supplies `openrouter` (without `OPENROUTER_API_KEY`), includes the CLI's own venv in `[agent.filesystem].read` when targeting a separate repo with its own `.venv`, and `_first_non_writable_tool` continues searching `PATH` when a binary exists in writable `ws/.venv/bin`. | ✓ VERIFIED | `strands_code_cli/sandbox/providers.py:194,610-643,726-743,755-756` removes `"openrouter"` from `_STATIC_EGRESS_SPECS` and routes `"openrouter"` through `_openrouter_egress_specs(env)`, selecting `"env://LITELLM_API_KEY"` when `nonempty_env("LITELLM_API_KEY", env)` and `not nonempty_env("OPENROUTER_API_KEY", env)` (preferring `"env://OPENROUTER_API_KEY"` when both are set) while keeping the companion unauthenticated `openrouter_models` (`openrouter.ai/api/v1/models*`) rule in `policy.dw`. `providers.py:442-456,493-517,545-607` tracks `cli_venv_dir` / `cli_venv_bin` (distinct from workspace `venv_dir` and guarded by `_valid_nonroot_dir` / `_REFUSED_ROOTS`), adds `cli_venv_dir` to `read` (never `write`), adds `cli_venv_dir/lib/python*/site-packages` to `exec` via `_python_extension_exec_dirs()`, and searches `(cli_venv_bin, venv_bin)` in `_resolve_cli_command`, `_resolve_monty_binary`, and `_resolve_tool_commands` before `PATH`. `strands_code_cli/sandbox/render.py:33-42,78-85,99-120` prepends deduplicated `(cli_venv_bin, venv_bin)` to `[agent.env].PATH` via `_validated_agent_path()` while keeping `_tool_read_dirs()` workspace-venv-scoped. `providers.py:331-348` fixes `_first_non_writable_tool()` to continue across remaining `bin_dirs` and `env_path` segments when `_usable_non_writable_candidate()` rejects a writable `ws/.venv/bin` candidate. Verified by `TestPhase26BoxInitFixes` (`tests/sandbox/test_box.py:1707-1914`) and live Python probe (`LIVE_PROBES_OK`). |
| 2 | `parse_github_spec("owner/repo@feature/foo")` parses slash-containing git refs cleanly, `SkillIndex.remove()` deletes by `entry.path.name` rather than `entry.name`, and `_lock.py` drift warnings never tell users to run `/skills remove` on a symlink. | ✓ VERIFIED | `strands_code_cli/memory/_github.py:98-160` partitions `@ref` via `_clean_repo_and_ref()` *before* splitting `repo_spec` on `/` in `_parse_owner_repo()` (`len(parts) == 2`), preserves trailing `/` for `@ref` paths in `_extract_https_github_rel()`, and tightens `_has_invalid_git_ref_chars()` to reject empty, leading-`/`, trailing-`/`, `//`, `..`, `\\`, `?`, `#`, `@{`, and unsafe chars. `strands_code_cli/memory/skills.py:274-327` adds `SkillIndex._local_skill_dir_name()` and `_remove_local_entry()` so `SkillIndex.remove()` targets `entry_resolved.name` only after verifying containment under `self.skills_dir.resolve()` and refusing symlinks (`entry.path.is_symlink()`, `SKILL.md` `entry.path.parent.is_symlink()`, and `(self.skills_dir / entry_resolved.name).is_symlink()`). `strands_code_cli/memory/_lock.py:273-277` aligns symlinked marketplace skill drift warnings to `"Skipped symlinked marketplace skill '{key}' — remove symlink to recover."` (matching `_lock.py:310-314`). Verified by `tests/memory/test_marketplace.py:169-193` and `tests/memory/test_skills.py:1616-1670`. |
| 3 | Bare `/skills marketplace`, `/init`, and `/memory revise` catch `ValueError` fail-soft without crashing `run_loop()`, and `/memory revise  Section  instr` parses with arbitrary whitespace. | ✓ VERIFIED | `strands_code_cli/dispatch/skills_cmd.py:124-141,246-257` routes bare `/skills marketplace` through `_marketplace_list_sub_reply` inside `try ... except ValueError as exc: return sanitize_display(exc)` and guards `skills.reload()` in `_skills_reload()` with `except ValueError as exc: return f"Skills reload failed: {sanitize_display(exc)}"`. `strands_code_cli/dispatch/memory_cmd.py:208-243` strips `arg` before partitioning (`arg.strip().partition(" ")`) in `_revise_action()`, guards `read_memory_section(section)` with `except ValueError as exc: return ("reply", sanitize_display(exc))`, and guards `scan_repo()` + `load_memory()` in `_init_action()`. Horizontal backports in `strands_code_cli/loop/memory_review.py:388-420` (`_reload_changed_memory`, `_boundary_revise_seed`) and `strands_code_cli/loop/core.py:548-569` (`_dispatch_turn_input` `try/except ValueError` safety net returning `("reply", sanitize_display(exc), text)`) prevent any `ValueError` from crashing `run_loop()`. Verified by `tests/memory/test_skills.py:1672-1697`, `tests/memory/test_memory_curate.py:1416-1486`, and `tests/loop/test_loop_routing.py:2032-2071`. |

---

## 2. Requirements, Locked Decisions & Bug Register Coverage

### Requirements (`REQUIREMENTS.md`)

| Requirement | Source Plans | Description | Status | Evidence |
|---|---|---|---|---|
| `SANDBOX-03` | `26-01` | Dynamic `openrouter` egress `LITELLM_API_KEY` fallback, read-only cross-repo CLI venv in `[agent.filesystem].read` / `exec` / launcher / `monty` / `PATH`, non-aborting `_first_non_writable_tool` `PATH` fallback, and `strands-agents/box v0.3.3` compatibility audit | ✓ SATISFIED | `strands_code_cli/sandbox/providers.py:194,313-607,726-756`, `strands_code_cli/sandbox/render.py:33-42,78-120`, `docs/QUICKSTART.md:449-465`, `tests/sandbox/test_box.py:1707-1914`. |
| `SKILL-05` | `26-02` | Slash-containing git refs in `parse_github_spec()`, `entry.path.name`-based local `SkillIndex.remove()` with symlink refusal, and `_lock.py` `"remove symlink to recover."` drift warning alignment | ✓ SATISFIED | `strands_code_cli/memory/_github.py:98-160`, `strands_code_cli/memory/skills.py:274-327`, `strands_code_cli/memory/_lock.py:273-277`, `tests/memory/test_marketplace.py:169-193`, `tests/memory/test_skills.py:1616-1670`. |
| `DISP-01` | `26-02` | Fail-soft `ValueError` handling with `sanitize_display()` across bare `/skills marketplace`, `/skills reload`, `/init`, `/memory revise`, `loop/memory_review.py`, and `_dispatch_turn_input()`, plus `/memory revise` multi-space arg trimming | ✓ SATISFIED | `strands_code_cli/dispatch/skills_cmd.py:124-141,246-257`, `strands_code_cli/dispatch/memory_cmd.py:208-243`, `strands_code_cli/loop/memory_review.py:388-420`, `strands_code_cli/loop/core.py:548-569`, `tests/memory/test_skills.py:1672-1697`, `tests/memory/test_memory_curate.py:1416-1486`, `tests/loop/test_loop_routing.py:2032-2071`. |

### Locked Decisions (`26-CONTEXT.md`)

| Decision | Summary | Status | Evidence |
|---|---|---|---|
| `D-01` | `openrouter` dual-env egress (`LITELLM_API_KEY` fallback, `OPENROUTER_API_KEY` priority, unauth `openrouter_models`) | ✓ VERIFIED | `strands_code_cli/sandbox/providers.py:610-643,726-743,755-756`, `tests/sandbox/test_box.py:1710-1749`. |
| `D-02` | Full read-only cross-repo CLI venv (`read`, `site-packages` `exec`, `cli_venv_bin` launcher/`monty`/tool lookup, `PATH` prepend, non-aborting `_first_non_writable_tool`) | ✓ VERIFIED | `strands_code_cli/sandbox/providers.py:313-607`, `strands_code_cli/sandbox/render.py:33-42,78-120`, `tests/sandbox/test_box.py:1751-1848`. |
| `D-03` | Fail-soft slash `ValueError` handling + horizontal backport (`memory_review.py`, `loop/core.py`) + `/memory revise` whitespace trimming | ✓ VERIFIED | `strands_code_cli/dispatch/skills_cmd.py:124-141,246-257`, `strands_code_cli/dispatch/memory_cmd.py:208-243`, `strands_code_cli/loop/memory_review.py:388-420`, `strands_code_cli/loop/core.py:548-569`. |
| `D-04` | Slash git refs (`_github.py`), containment-verified `entry.path.name` removal (`skills.py`), symlink drift warning parity (`_lock.py`) | ✓ VERIFIED | `strands_code_cli/memory/_github.py:98-160`, `strands_code_cli/memory/skills.py:274-327`, `strands_code_cli/memory/_lock.py:273-277`. |
| `D-05` | Upstream `strands-agents/box v0.3.3` CLI/schema/egress audit & `docs/QUICKSTART.md` sync | ✓ VERIFIED | `strands_code_cli/sandbox/doctor.py:22-35,101-111`, `strands_code_cli/sandbox/box.py`, `docs/QUICKSTART.md:449-465`, `tests/sandbox/test_box.py:1850-1914`. |

### Audit Bug Register (`.planning/todos/done/2026-11-29-fix-sandbox-skills-and-dispatch-bugs.md`)

| Bug # | Severity | Summary | Status | Live `HEAD` Verification |
|---|---|---|---|---|
| `#1` | HIGH | `openrouter` emits `env://LITELLM_API_KEY` when `LITELLM_API_KEY` supplies `openrouter` without `OPENROUTER_API_KEY` | ✓ FIXED | `sandbox/providers.py:726-743`, `tests/sandbox/test_box.py:1710-1749`. |
| `#2` | HIGH | Cross-repo `box init` includes CLI venv in `read`, `site-packages` `exec`, launcher/`monty`/tools, and `PATH` (never `write`) when `ws/.venv` exists | ✓ FIXED | `sandbox/providers.py:442-456,493-607`, `sandbox/render.py:33-42,78-85`, `tests/sandbox/test_box.py:1751-1816`. |
| `#3` | MEDIUM | `_first_non_writable_tool` continues searching remaining bin dirs and `PATH` when writable `ws/.venv/bin` candidate is rejected | ✓ FIXED | `sandbox/providers.py:331-348`, `tests/sandbox/test_box.py:1818-1848`. |
| `#4` | MEDIUM | Fail-soft `ValueError` guards in bare `/skills marketplace`, `/skills reload`, `/memory revise`, `/init`, `loop/memory_review.py`, and `_dispatch_turn_input()` | ✓ FIXED | `dispatch/skills_cmd.py:132-135,246-257`, `dispatch/memory_cmd.py:215-218,233-237`, `loop/memory_review.py:392-396,410-413`, `loop/core.py:548-569`. |
| `#5` | MEDIUM | `parse_github_spec` parses slash-containing git refs (`owner/repo@feature/foo`, `https://github.com/owner/repo@release/v1.0`) while keeping strict ref checks | ✓ FIXED | `memory/_github.py:98-160`, `tests/memory/test_marketplace.py:169-193`. |
| `#6` | MEDIUM | `SkillIndex.remove()` deletes mismatched local directories by verified `entry.path.name` inside `self.skills_dir` without touching siblings or symlinks | ✓ FIXED | `memory/skills.py:274-327`, `tests/memory/test_skills.py:1616-1653`. |
| `#7` | LOW | `/memory revise  Build  keep it short` strips `arg` before partitioning `<section>` and `<instruction>` | ✓ FIXED | `dispatch/memory_cmd.py:211`, `tests/memory/test_memory_curate.py:1416-1431`. |
| `#8` | LOW | Symlinked marketplace skill drift warning in `_lock.py` advises `"remove symlink to recover."` instead of `/skills remove` | ✓ FIXED | `memory/_lock.py:273-277`, `tests/memory/test_skills.py:1655-1670`. |

---

## 3. STRIDE Threat Register Verification (`26-01` & `26-02`)

| Threat ID | Component | Severity | Mitigation Verified on `HEAD` | Status |
|---|---|---|---|---|
| `T-26-01` | `sandbox/providers.py`, `render.py` | high | `_valid_nonroot_dir` (`_REFUSED_ROOTS` check) blocks `/usr` etc.; `cli_venv_dir` is added only to `read_paths` and its `site-packages` to `exec_paths`, never `write_paths`. | ✓ MITIGATED |
| `T-26-02` | `sandbox/providers.py:_first_non_writable_tool` | medium | Iterates `bin_dirs` and `env_path` exclusively through `_usable_non_writable_candidate()`, skipping binaries or shebangs resolving inside `write_paths`. | ✓ MITIGATED |
| `T-26-03` | `sandbox/providers.py:_openrouter_egress_specs` | high | Emits symbolic `env://LITELLM_API_KEY` or `env://OPENROUTER_API_KEY` secret refs only (never raw keys), prefers `OPENROUTER_API_KEY`, and preserves canonical lowercase hosts. | ✓ MITIGATED |
| `T-26-04` | `memory/_github.py` | medium | Partitions `@ref` before splitting `owner/repo` on `/`, enforces `len(parts) == 2`, and rejects empty, `..`, leading/trailing `/`, `//`, and unsafe chars. | ✓ MITIGATED |
| `T-26-05` | `memory/skills.py` | high | `_local_skill_dir_name()` verifies containment under `self.skills_dir.resolve()` and rejects symlinked skill dirs and `SKILL.md` symlink parents before calling `remove_skill()`. | ✓ MITIGATED |
| `T-26-06` | `dispatch/*`, `loop/memory_review.py`, `loop/core.py` | medium | Catches `ValueError` across all affected handlers, peer `memory_review.py` callers, and `_dispatch_turn_input()`, sanitizing error text with `sanitize_display()`. | ✓ MITIGATED |

---

## 4. Artifacts, Key Links & Hygiene Checks

### Modified Implementation, Test & Doc Artifacts (3-Level Check)

| Artifact | Exists | Substantive | Wired | Details |
|---|---|---|---|---|
| `strands_code_cli/sandbox/providers.py` | ✓ | ✓ | ✓ | `_openrouter_egress_specs`, `_resolve_cli_venv_dir`, `_distinct_cli_venv_dir`, `_venv_site_packages_dirs`, multi-bin `_first_non_writable_tool`, `_resolve_cli_command`, `_resolve_monty_binary`, and `resolve_runtime_paths`. |
| `strands_code_cli/sandbox/render.py` | ✓ | ✓ | ✓ | Multi-bin `_validated_agent_path` wired from `_render_agent_env` with workspace-scoped `_tool_read_dirs`. |
| `docs/QUICKSTART.md` | ✓ | ✓ | ✓ | Updated `openrouter` egress table row and added cross-repo CLI venv + `strands-agents/box v0.3.1–v0.3.3` compatibility note (`L449-465`). |
| `strands_code_cli/memory/_github.py` | ✓ | ✓ | ✓ | `_has_invalid_git_ref_chars`, `_parse_owner_repo`, `_clean_repo_and_ref`, `_extract_https_github_rel`, and `parse_github_spec`. |
| `strands_code_cli/memory/skills.py` | ✓ | ✓ | ✓ | `SkillIndex._local_skill_dir_name` and `_remove_local_entry` wired into `SkillIndex.remove`. |
| `strands_code_cli/memory/_lock.py` | ✓ | ✓ | ✓ | `_verify_single_skill_dir` emits `"Skipped symlinked marketplace skill '{key}' — remove symlink to recover."`. |
| `strands_code_cli/dispatch/skills_cmd.py` | ✓ | ✓ | ✓ | `_skills_reload` and `_skills_marketplace_cmd` guard `ValueError` and return sanitized replies. |
| `strands_code_cli/dispatch/memory_cmd.py` | ✓ | ✓ | ✓ | `_revise_action` strips `arg` and guards `read_memory_section`; `_init_action` guards `scan_repo` + `load_memory`. |
| `strands_code_cli/loop/memory_review.py` | ✓ | ✓ | ✓ | `_reload_changed_memory` and `_boundary_revise_seed` catch `ValueError` fail-soft. |
| `strands_code_cli/loop/core.py` | ✓ | ✓ | ✓ | `_dispatch_turn_input` wraps `dispatch()` in `try/except ValueError` returning `("reply", sanitize_display(exc), text)`. |
| `tests/` regression suites | ✓ | ✓ | ✓ | Added coverage in `tests/sandbox/test_box.py`, `tests/memory/test_marketplace.py`, `tests/memory/test_skills.py`, `tests/memory/test_memory_curate.py`, and `tests/loop/test_loop_routing.py`. |
| `.planning/todos/done/2026-11-29-fix-sandbox-skills-and-dispatch-bugs.md` | ✓ | ✓ | ✓ | Archived in `.planning/todos/done/`; absent from `.planning/todos/pending/`. |

### Anti-Pattern, Stale-Reference & Repo Invariant Checks

- **Debt markers (`TBD|FIXME|XXX|TODO|HACK|PLACEHOLDER`):** `0` matches across all 9 modified implementation files (`providers.py`, `render.py`, `_github.py`, `skills.py`, `_lock.py`, `skills_cmd.py`, `memory_cmd.py`, `memory_review.py`, `core.py`).
- **Upstream boundary (`D-24`):** `git diff ee42ea2 -- strands_code_agent/` is empty (exit `0`).
- **DAG & complexity gates:** `lint-imports` (`5 kept, 0 broken` across `77 files, 306 dependencies`), `xenon --max-absolute B` (`CC <= 10` across `strands_code_cli`, `tests`, `scripts`).
- **Restricted-module hygiene:** `tests/cost/test_cost_context.py` (`100 passed, 2 warnings in 9.55s`, exit `0`).

---

## 5. Live Verification Command Outputs (Executed on `HEAD` `39472fa`)

- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q`
  → `2275 passed, 20 deselected, 1129 warnings in 65.99s (0:01:05)` (exit `0`)
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/rig/ -q`
  → `53 passed in 1.41s` (exit `0`)
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/cost/test_cost_context.py -q`
  → `100 passed, 2 warnings in 9.55s` (exit `0`)
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/sandbox/ -q`
  → `58 passed, 1 deselected in 3.01s` (exit `0`)
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/memory/test_marketplace.py tests/memory/test_skills.py tests/memory/test_memory_curate.py tests/loop/test_loop_routing.py -q`
  → `256 passed, 1 deselected, 15 warnings in 7.05s` (exit `0`)
- `uv run --group dev ruff check strands_code_cli tests scripts`
  → `All checks passed!` (exit `0`)
- `uv run --group dev ruff format --check strands_code_cli tests scripts`
  → `186 files already formatted` (exit `0`)
- `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts`
  → exit `0` (`CC <= 10` across `strands_code_cli`, `tests`, and `scripts`)
- `uv run --group dev lint-imports`
  → `Analyzed 77 files, 306 dependencies. ... Contracts: 5 kept, 0 broken.` (exit `0`)
- `uv lock --check`
  → `Resolved 143 packages in 2ms` (exit `0`)
- `test -z "$(git diff ee42ea2 -- strands_code_agent/)"`
  → exit `0` (empty)

---

_Verified: 2026-12-01T12:46:00Z_
_Verifier: gsd-verifier_
