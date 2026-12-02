---
phase: "24"
slug: "policy-security-symlink-hardening"
status: verified
# threats_open = count of OPEN threats at or above workflow.security_block_on severity (the blocking gate)
threats_open: 0
asvs_level: 1
created: "2026-11-29"
---

# Phase 24 — Security

> Per-phase security contract: threat register, remediation verification, accepted risks, and audit trail.

---

## Trust Boundaries

| Boundary | Description | Data Crossing |
|----------|-------------|---------------|
| `Policy Allow Rules -> Filesystem Scope (policy/scope.py, policy/core.py, policy/diff_gate.py, policy/policy_gate.py, dispatch/attachments.py)` | Untrusted/arbitrary tool `path` inputs crossing `decide()`, `confine()`, `effective_roots()`, `/diff`, and `@file`/`/file` attachment resolution | Exact-file allow rules resolve strictly to the target file (`_rule_base_dir`), filename-prefix globs return `None`, fallback checks in `_decide_file_tool()` and `_decide_read_or_search_tool()` confine solely to canonical `(base, /tmp)`, and `attachments.py` rejects any non-`Allow` read verdict (`f0f5483`) |
| `Agent Shell Tool -> git fetch Auto-Allow Gate (policy/core.py)` | Untrusted `git fetch` CLI arguments crossing the zero-prompt `Allow()` fast path (`is_fetch_get()`) | Replaced denylist with strict exact read-only safe-flag allowlist (`--dry-run`, `-q`/`--quiet`, `-v`/`--verbose`, `--tags`, `--no-tags`, `--all`, `--no-recurse-submodules`, positive ASCII-int `--depth`/`--jobs`), `--` separator, and safe positional ref/remote validation (`:` and leading `-`/`+`/`/`/`.`/`~` rejected in `f0f5483`) |
| `Agent shell & CodeAct shell() -> [[deny]] Matcher (policy/core.py, policy/codeact.py)` | Untrusted `env -S`, exec-wrapper flags, POSIX `VAR=val` prefixes, and `sh -c` payloads crossing `PolicyConfig` deny evaluation before host `subprocess.run` | Shared `shell_deny_candidates()` unwrapping in `policy/core.py` (used by `codeact_shell` and horizontally backported into `_match_command_rule(..., is_allow=False)` strictly for `shell` `[[deny]]` rules) strips POSIX assignments, bundled/glued/spaced `env -S` payloads (depth 4), `env` arg flags (`-u`/`-C`/`-a`), and `exec -a` / wrapper flags (`a2d115f`) while keeping `[[allow]]` strict |
| `Symlinked Roots & Repo .agent/ -> Host Filesystem (platform_io.py, dispatch/attachments.py, memory/memory_file.py)` | Boundary distinguishing explicitly trusted workspace/`/tmp` root symlinks from untrusted leaf, nested traversal, or `.agent/` directory symlinks | `refuse_symlink_under_roots()` tracks `hit_stop` on trusted stop roots while refusing leaf/inner symlinks; `attachments.py` anchors `_walk_root_pairs` on raw `(cwd, real_base)` and `(/tmp, real_tmp)`; `_ScanReader.read()` delegates to `refuse_symlink_under_roots()` via `_is_scan_forbidden()`, skipping symlinked `.agent/` during `scan_repo()` while `load_memory()` remains fail-loud |

---

## Threat Register

Audited against Phase 24 Wave 1 (`def4ef2`), Wave 2 (`6eacff7`), UAT pre-check fixes (`f0f5483`, `76bff41`), security remediation commit (`a2d115f`), [scope.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/policy/scope.py), [policy/core.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/policy/core.py), [codeact.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/policy/codeact.py), [diff_gate.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/policy/diff_gate.py), [policy_gate.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/policy/policy_gate.py), [platform_io.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/platform_io.py), [attachments.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/dispatch/attachments.py), [memory_file.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/memory/memory_file.py), `24-UAT.md` (`4/4` passed), and ASVS Level 1 checks on `a2d115f` at `security_block_on: high`.

| Threat ID | Category | Component | Severity | Disposition | Mitigation | Status |
|-----------|----------|-----------|----------|-------------|------------|--------|
| `T-24-01` | Elevation of Privilege (`SEC-01`) | [scope.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/policy/scope.py#L61-L135), [core.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/policy/core.py#L1128-L1186), [diff_gate.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/policy/diff_gate.py#L365-L418), [attachments.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/dispatch/attachments.py#L73-L103) | high | mitigate | Exact-file `_rule_base_dir()` returns `Path(expanded)` (never `.parent`); filename-prefix globs return `None`; `_decide_file_tool()` and `_decide_read_or_search_tool()` confine fallback checks strictly to `_default_scope_roots(base)`; pre-UAT fix (`f0f5483`) updated `_is_candidate_safe` and `_resolve_attachment_target` to reject non-`Allow` read verdicts; `*` allow rules keep downgrading sensitive/protected paths (`.env*`, `~/.ssh/`, `~/.aws/`, `.agent/`, `.git/`) to `Prompt`. | closed |
| `T-24-02` | Elevation of Privilege / RCE (`SEC-02`) | [policy/core.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/policy/core.py#L217-L230) & [L996-L1066](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/policy/core.py#L996-L1066) | high | mitigate | Replaced denylist with strict read-only safe-flag allowlist (`_FETCH_SAFE_STANDALONE_FLAGS`, positive ASCII-int `_FETCH_SAFE_VALUE_FLAGS`), optional `--` positional switch, and `_is_safe_git_fetch_positional()` blocking leading `-`/`+`/`/`/`.`/`~` and any `:` (`f0f5483`), preventing `--upload=`, `-p`/`-P`/`-af`/`-pf`/`-fu`, SCP SSH URLs, colon/force refspecs, local repos, and `file://` while keeping `git fetch origin` `Allow()`. | closed |
| `T-24-03` | Tampering / Security Bypass (`SEC-03`) | [policy/core.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/policy/core.py#L195-L216) & [L711-L863](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/policy/core.py#L711-L863), [codeact.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/policy/codeact.py#L32-L38) | high | mitigate | **Initial audit found 2 live bypasses & remediated in `a2d115f`:** `_extract_env_short_split` unwraps bundled short flags containing `S` (`-iS`, `-vS`, `-ivS`, `-iS<payload>`, stopping on `-u`/`-C`/`-a`); `_ENV_ARG_FLAGS` + `_short_flag_consumes_next` handle `-iu PATH`, `-iC /tmp`, `-ia fake`; `_EXEC_WRAPPER_ARG_FLAGS["exec"]` adds `"-a"` (`exec -a`, `exec -ca`, `timeout -vk`); `_unwrap_shell_step` strips leading POSIX `VAR=val` assignments; live GNU `env`/CodeAct/`decide` PoCs across 60+ vectors verified `Deny` after final edit. | closed |
| `T-24-04` | Elevation of Privilege — Rule Widening (`SEC-03`) | [policy/core.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/policy/core.py#L866-L887) | medium | mitigate | `_match_command_rule()` gates `_match_shell_deny_rule()` strictly on `if not is_allow:`; `is_allow=True` still requires metachar-free `norm` and whitespace word-boundary prefix match only (live probe confirmed `Prompt` across all wrapped/`FOO=1` commands under `[[allow]]`). | closed |
| `T-24-05` | Tampering / Information Disclosure (`SEC-04`) | [memory_file.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/memory/memory_file.py#L405-L439) | low | mitigate | `_ScanReader.read()` delegates symlink validation to `platform_io.refuse_symlink_under_roots(path, (self._root,), "repo scan file")` via `_is_scan_forbidden()`, silently skipping symlinked leaves and intermediate symlinked directories (`.agent/`, subdirs) during `scan_repo()` while `load_memory()` continues raising `ValueError` fail-loud. | closed |
| `T-24-06` | Elevation of Privilege / Symlink Escape (`SEC-04`) | [platform_io.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/platform_io.py#L66-L103), [attachments.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/dispatch/attachments.py#L303-L410) | medium | mitigate | `refuse_symlink_under_roots()` sets `hit_stop = True` on `cur in stop` and only invokes `refuse_symlink(..., max_ancestors=1)` when `not checked_parent and not hit_stop`; `attachments.py` anchors `_walk_root_pairs` on raw `(cwd, real_base)` and `(/tmp, real_tmp)` so trusted root symlinks work while leaf and nested `..` symlinks are refused. | closed |
| `T-24-SC` | Tampering (Supply Chain) | [pyproject.toml](file:///home/csaba/repos/AWS/strands-code/pyproject.toml), [uv.lock](file:///home/csaba/repos/AWS/strands-code/uv.lock) | high | accept | Zero dependencies added or changed in Phase 24 (`git diff f1d0dfc..HEAD -- pyproject.toml uv.lock` empty; `uv lock --check` passed `Resolved 143 packages in 2ms`). | closed |

*Status: `open` · `closed`*
*Severity: `critical` > `high` > `medium` > `low` — only `open` threats at or above `workflow.security_block_on` (`high`) count toward `threats_open`*
*Disposition: `mitigate` (implementation verified) · `accept` (documented risk) · `transfer` (third-party)*

---

## Accepted Risks Log

| Risk ID | Threat Ref | Rationale | Accepted By | Date |
|---------|------------|-----------|-------------|------|
| `R-24-01` | `T-24-SC` | Phase 24 added zero third-party or workspace package dependencies; lockfile integrity verified unchanged via `uv lock --check` (`143 packages`). | secure-phase L1 audit | 2026-11-29 |
| `R-24-02` | `T-24-03` | Residual L3 / multi-layer `shell` `[[deny]]` edge surface noted during `a2d115f` probing (`decide("shell", ...)` is prefix-based advisory defense-in-depth alongside interactive `Prompt`, not `Allow`): (1) `sh -c "env ... \"arg\""` escaped inner double quotes in `normalise_command()`, (2) `env -S "sh -c '...'"` nested shell invocation inside `-S`, and (3) 4+ chained exec wrappers (`for _ in range(4):` appends 4 layers then exits before emitting 4th unwrapped command). Note: `codeact_shell` does not use `normalise_command()` and `sh -c 'env ...'` / depth <= 3 chains already `Deny`. Can be tightened later with `shell` normalization refinement if desired. | secure-phase L1 audit | 2026-11-29 |

---

## Security Audit Trail

| Audit Date | Threats Total | Closed | Open | Run By |
|------------|---------------|--------|------|--------|
| 2026-11-29 | 7 | 7 | 0 | `gsd-security-auditor` ASVS L1 audit (Pass 1 on `76bff41` flagged `T-24-03` HIGH bundled GNU `env` `-iS`/`-vS` & `exec -a` bypasses; remediated in `a2d115f` across `policy/core.py`, `tests/policy/test_codeact.py`, `tests/policy/test_policy.py` with full suite `2203 passed, 20 deselected`; Pass 2 re-audit on `a2d115f` verified `7/7` closed across live `SEC-01`..`SEC-04` PoCs, `tests/policy/` `384 passed`, `ruff check` `All checks passed!`, `ruff format --check` `186 files already formatted`, `xenon --max-absolute B` exit `0`, `lint-imports` `5 kept, 0 broken`, `uv lock --check` `143 packages`, and `git diff ee42ea2 -- strands_code_agent/` empty [`D-24`]) |

---

## Sign-Off

- [x] All threats have a disposition (`mitigate` / `accept` / `transfer`)
- [x] Accepted risks documented in Accepted Risks Log
- [x] `threats_open: 0` confirmed
- [x] `status: verified` set in frontmatter

**Approval:** verified 2026-11-29
