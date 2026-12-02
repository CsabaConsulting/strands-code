---
phase: "26"
slug: "sandbox-box-init-skills-slash-dispatch"
status: verified
# threats_open = count of OPEN threats at or above workflow.security_block_on severity (the blocking gate)
threats_open: 0
asvs_level: 1
created: "2026-12-01"
---

# Phase 26 — Security

> Per-phase security contract: threat register, remediation verification, accepted risks, and audit trail.

---

## Trust Boundaries

| Boundary | Description | Data Crossing |
|----------|-------------|---------------|
| `CLI Virtualenv (py_bin.parent.parent) -> Strands Box Filesystem Policy (sandbox/providers.py, sandbox/render.py)` | Cross-repo `cli_venv_dir` needs `read`, `site-packages` `exec`, `[tool.*]` `read`, launcher/`monty` resolution, and `PATH` prepend without becoming writable or admitting system roots (`/usr`) | `_valid_nonroot_dir` (`providers.py:433-439`) resolves `os.path.realpath` and rejects `_REFUSED_ROOTS` (`platform_io.py:21-37`); `resolve_runtime_paths()` (`providers.py:545-583`) adds `cli_venv_dir` only to `read_paths` (`L565`) and its `site-packages` to `exec_paths` (`L582`), never `write_paths` (`L576`); `_tool_read_dirs()` (`render.py:105-120`) grants read-only `[tool.{pytest,ruff,uv}]` access while `_tool_write_line()` (`render.py:123-129`) stays scoped to `ws` / `code_cache` |
| `Workspace .venv/bin -> Box [tool.*] Allowlist (sandbox/providers.py:_first_non_writable_tool)` | Host-approved `[tool.*]` entries must never resolve to binaries or shebang interpreters inside sandbox-writable paths (`write_paths`) | `_first_non_writable_tool()` (`providers.py:331-348`) checks `_usable_non_writable_candidate()` (`L300-310`) + `_valid_shebang()` (`L293-297`) across `(cli_venv_bin, venv_bin)` and `PATH`, skipping writable targets/symlinks/interpreters without aborting `PATH` fallback |
| `Host Env Vars (LITELLM_API_KEY / OPENROUTER_API_KEY) -> box.toml & policy.dw (sandbox/providers.py, sandbox/render.py)` | Egress config must reference env-var names symbolically (`env://...`), omit secret material, and enforce canonical lowercase hostnames (`strands-agents/box v0.3.3` `#553`) | `_openrouter_egress_specs()` (`providers.py:726-743`) emits `env://OPENROUTER_API_KEY` (preferred) or `env://LITELLM_API_KEY` with lowercase destinations (`openrouter.ai/api/v1/chat/*`, `openrouter.ai/api/alpha/decisions`) and keeps secret-less `openrouter_models` policy-only in `policy.dw` (`render.py:156-170,214-254`) |
| `Untrusted GitHub Spec -> API URL Construction (memory/_github.py)` | Slash-containing git refs must parse cleanly without URL authority/query/fragment injection, traversal (`..`, `.`), or extra pre-`@` path segments | `parse_github_spec()` (`_github.py:150-158`) rejects unsafe chars/backslashes, `_extract_https_github_rel()` (`L132-147`) blocks non-HTTPS/non-`github.com`/userinfo/port/query/fragment, `_clean_repo_and_ref()` (`L124-129`) partitions `@ref` before `_parse_owner_repo()` (`L115-121`) enforces `len(parts) == 2`, and `_has_invalid_git_ref_chars()` (`L98-104`) rejects `..`, `\`, `?`, `#`, `@{`, empty, and `.` segments |
| `Untrusted SKILL.md Frontmatter -> Directory Removal (memory/skills.py, memory/_lock.py)` | Mismatched frontmatter `name:` or symlinked skill trees must never steer `shutil.rmtree` to sibling or outside directories | `SkillIndex._local_skill_dir_name()` (`skills.py:274-292`) and `_remove_local_entry()` (`L294-296`) derive the directory strictly from `entry.path` verified under `self.skills_dir.resolve()` with explicit symlink refusal (`entry.path.is_symlink()`, `SKILL.md` parent symlink, and `(self.skills_dir / entry_resolved.name).is_symlink()`) before `remove_skill()` (`L329-352`); `_verify_single_skill_dir()` (`_lock.py:273-277`) emits `"remove symlink to recover."` |
| `Untrusted YAML / Symlinks / ANSI Errors -> Slash Dispatch & REPL Loop (dispatch/*, loop/*)` | Malformed YAML, symlinked files/dirs, or ANSI-laced `ValueError` messages must degrade fail-soft without crashing `run_loop()` or injecting terminal escapes | `_skills_reload()` & `_skills_marketplace_cmd()` (`skills_cmd.py:124-141,246-257`), `_revise_action()` & `_init_action()` (`memory_cmd.py:208-243`), `_reload_changed_memory()` & `_boundary_revise_seed()` (`memory_review.py:388-420`), and `_dispatch_turn_input()` (`loop/core.py:548-572`) catch `ValueError` fail-soft and scrub diagnostics via `sanitize_display()` |

---

## Threat Register

Audited against Phase 26 Plan 01 (`9293d76`), Plan 02 (`39472fa`), pre-UAT & UAT (`c666098`, `4/4` passed), `HEAD` (`78d229f`), runtime files ([providers.py](../../../strands_code_cli/sandbox/providers.py), [render.py](../../../strands_code_cli/sandbox/render.py), [_github.py](../../../strands_code_cli/memory/_github.py), [skills.py](../../../strands_code_cli/memory/skills.py), [_lock.py](../../../strands_code_cli/memory/_lock.py), [skills_cmd.py](../../../strands_code_cli/dispatch/skills_cmd.py), [memory_cmd.py](../../../strands_code_cli/dispatch/memory_cmd.py), [memory_review.py](../../../strands_code_cli/loop/memory_review.py), [core.py](../../../strands_code_cli/loop/core.py)), and ASVS Level 1 checks at `security_block_on: high`.

| Threat ID | Category | Component | Severity | Disposition | Mitigation | Status |
|-----------|----------|-----------|----------|-------------|------------|--------|
| `T-26-01` | Elevation of Privilege (Sandbox Write Escape / Root Mount) (`SANDBOX-03`) | [providers.py](../../../strands_code_cli/sandbox/providers.py#L433-L583), [render.py](../../../strands_code_cli/sandbox/render.py#L33-L129), [platform_io.py](../../../strands_code_cli/platform_io.py#L21-L37) | high | mitigate | `_valid_nonroot_dir()` (`providers.py:433-439`) resolves `os.path.realpath()` and rejects `_REFUSED_ROOTS` (`/usr`, `/`, `/bin`, etc.); `_resolve_cli_venv_dir()` (`L442-445`) and `_distinct_cli_venv_dir()` (`L448-450`) track distinct `cli_venv_dir` added only to `read_paths` (`L565`) and `site-packages` `exec_paths` (`L493-517,582`), never `write_paths` (`L576`); `_tool_read_dirs()` (`render.py:105-120`) grants read-only `[tool.*]` access while `_tool_write_line()` (`L123-129`) restricts writes to `ws`/`code_cache`. Verified by [test_box.py](../../../tests/sandbox/test_box.py#L1760-L1816) & `L1916-1964` plus live PoC rejecting symlink `fake_usr_venv -> /usr`. | closed |
| `T-26-02` | Tampering (Mutable Trusted Binary Registration) (`SANDBOX-03`) | [providers.py](../../../strands_code_cli/sandbox/providers.py#L293-L361) | medium | mitigate | `_first_non_writable_tool()` (`L331-348`) iterates `_normalize_bin_dirs(venv_bins)` and `PATH` segments through `_usable_non_writable_candidate()` (`L300-310`) and `_valid_shebang()` (`L293-297`), rejecting binaries, symlink targets, and shebang interpreters resolving inside `write_paths` without aborting remaining `PATH` lookup. Verified by [test_box.py](../../../tests/sandbox/test_box.py#L1818-L1848) plus live PoC rejecting symlink-to-`ws` and `#!<ws>/evil_py` shebang candidates. | closed |
| `T-26-03` | Information Disclosure / Egress Policy Confusion (`SANDBOX-03`) | [providers.py](../../../strands_code_cli/sandbox/providers.py#L610-L792), [render.py](../../../strands_code_cli/sandbox/render.py#L156-L254) | high | mitigate | `_openrouter_egress_specs()` (`providers.py:726-743`) emits symbolic `env://OPENROUTER_API_KEY` (preferred) or `env://LITELLM_API_KEY` refs only without serializing raw key values, keeps secret-less `openrouter_models` out of `box.toml` (`render.py:157-158`) and policy-only in `policy.dw` (`L214-254`), and preserves canonical lowercase hostnames (`v0.3.3` `#553`). Verified by [test_box.py](../../../tests/sandbox/test_box.py#L1850-L1914) plus live `init_box_config()` PoC. | closed |
| `T-26-04` | Tampering / Path Traversal (`SKILL-05`) | [_github.py](../../../strands_code_cli/memory/_github.py#L87-L159) | medium | mitigate | `parse_github_spec()` (`L150-158`) rejects unsafe chars and `\`, `_extract_https_github_rel()` (`L132-147`) enforces `https://github.com` with no port/userinfo/query/fragment and preserves `@ref` trailing slashes, `_clean_repo_and_ref()` (`L124-129`) partitions `@ref` before `_parse_owner_repo()` (`L115-121`) enforces `len(parts) == 2`, and `_has_invalid_git_ref_chars()` (`L98-104`) rejects `..`, `\`, `?`, `#`, `@{`, empty, and `.` segments. Verified by [test_marketplace.py](../../../tests/memory/test_marketplace.py#L149-L197) plus live adversarial PoC. | closed |
| `T-26-05` | Tampering / Symlink Escape (Arbitrary Dir Delete) (`SKILL-05`) | [skills.py](../../../strands_code_cli/memory/skills.py#L274-L352), [_lock.py](../../../strands_code_cli/memory/_lock.py#L265-L277) | high | mitigate | `SkillIndex._local_skill_dir_name()` (`skills.py:274-292`) and `_remove_local_entry()` (`L294-296`) derive local removal strictly from `entry.path` resolved directly under `self.skills_dir.resolve()`, rejecting `entry.path.is_symlink()`, `SKILL.md` parent symlinks, and `(self.skills_dir / entry_resolved.name).is_symlink()` before `remove_skill()` (`L329-352`); `_verify_single_skill_dir()` (`_lock.py:273-277`) emits `"Skipped symlinked marketplace skill '<key>' — remove symlink to recover."`. Verified by [test_skills.py](../../../tests/memory/test_skills.py#L1616-L1670) plus live symlink PoC. | closed |
| `T-26-06` | Denial of Service (REPL Crash) & Injection (ANSI/Ctrl) (`DISP-01`, `D-24`) | [skills_cmd.py](../../../strands_code_cli/dispatch/skills_cmd.py#L124-L141,L246-L257), [memory_cmd.py](../../../strands_code_cli/dispatch/memory_cmd.py#L208-L243), [memory_review.py](../../../strands_code_cli/loop/memory_review.py#L388-L420), [core.py](../../../strands_code_cli/loop/core.py#L548-L572) | medium | mitigate | Bare `/skills marketplace`, `_skills_reload()`, `/memory revise`, `/init`, horizontal backports `_reload_changed_memory()` / `_boundary_revise_seed()`, and `_dispatch_turn_input()` catch `ValueError` fail-soft and scrub errors with `sanitize_display()`; `/memory revise` strips `arg` before partitioning (`memory_cmd.py:211`). Verified by [test_skills.py](../../../tests/memory/test_skills.py#L1672-L1697), [test_memory_curate.py](../../../tests/memory/test_memory_curate.py#L1416-L1486), [test_loop_routing.py](../../../tests/loop/test_loop_routing.py#L2032-L2071), `TestLoopUsageWiring` in [test_cost_context.py](../../../tests/cost/test_cost_context.py#L1058-L1140), and `git diff ee42ea2 -- strands_code_agent/` (`0` bytes, `D-24`). | closed |

*Status: `open` · `closed`*
*Severity: `critical` > `high` > `medium` > `low` — only `open` threats at or above `workflow.security_block_on` (`high`) count toward `threats_open`*
*Disposition: `mitigate` (implementation verified) · `accept` (documented risk) · `transfer` (third-party)*

---

## Accepted Risks Log

| Risk ID | Threat Ref | Rationale | Accepted By | Date |
|---------|------------|-----------|-------------|------|
| *None* | — | All 6 Phase 26 threats verified closed via `mitigate` controls on `HEAD` (`78d229f`). | — | — |

---

## Security Audit Trail

| Audit Date | Threats Total | Closed | Open | Run By |
|------------|---------------|--------|------|--------|
| 2026-12-01 | 6 | 6 | 0 | `gsd-security-auditor` ASVS L1 audit on `HEAD` (`78d229f`, covering `9293d76`, `39472fa`, `c666098`): targeted suites (`395 passed, 2 deselected` across `tests/sandbox/test_box.py`, `tests/memory/test_marketplace.py`, `tests/memory/test_skills.py`, `tests/memory/test_memory_curate.py`, `tests/loop/test_loop_routing.py`, `tests/cost/test_cost_context.py`), active adversarial PoC probes (`ALL_POC_PROBES_PASSED` across `T-26-01`..`T-26-06`), `ruff check` (`All checks passed!`), `ruff format --check` (`186 files already formatted`), `xenon --max-absolute B` (`CC <= 10`, exit `0`), `lint-imports` (`77 files, 307 dependencies: 5 kept, 0 broken`), and `git diff ee42ea2 -- strands_code_agent/` (`0` bytes, `D-24`) |

---

## Sign-Off

- [x] All threats have a disposition (`mitigate` / `accept` / `transfer`)
- [x] Accepted risks documented in Accepted Risks Log (none required)
- [x] `threats_open: 0` confirmed
- [x] `status: verified` set in frontmatter

**Approval:** verified 2026-12-01
