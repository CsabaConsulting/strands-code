---
phase: "23"
slug: "v2-0-structural-review-hygiene"
status: verified
# threats_open = count of OPEN threats at or above workflow.security_block_on severity (the blocking gate)
threats_open: 0
asvs_level: 1
created: "2026-11-28"
---

# Phase 23 — Security

> Per-phase security contract: threat register, remediation verification, accepted risks, and audit trail.

---

## Trust Boundaries

| Boundary | Description | Data Crossing |
|----------|-------------|---------------|
| `Package Entry & DAG Composition -> Runtime Imports (strands_code_cli/__init__.py, pyproject.toml, platform_io.py)` | Early package load, CWD `.env` injection vectors, and cross-layer module dependencies across `strands_code_cli/` | `strands_code_cli/__init__.py` installs `disable_cwd_dotenv()` before exposing lazy `main`; `5` `import-linter` contracts actively enforce the 7-layer DAG, `entry` composition-root isolation across all `11` non-entry subpackages (`95d93cf`), leaf independence, `feature -> loop` isolation, and `loop.pump -> loop.core` isolation (`0` runtime cycles across `77` files) |
| `Shared DRY Input Validation & Atomic Persistence -> Policy/Transport/File Seams (platform_io.py, policy/, routing/transports.py, dispatch/attachments.py, ui/completer.py)` | Untrusted filenames, env API keys, TOML policy strings, `MONTY_BIN` paths, JSON payloads, and persisted config/cache writes | Unified `has_unsafe_chars(..., allow_whitespace=False, allow_newlines=False, allow_tabs=False, forbid_chars="")` (`67d65ff`) rejects `Cc`/`Cf` controls, `\t` (unless explicitly opted in via `allow_tabs=True` for TOML commands), UTF-16 surrogates, and Bidi overrides; `reject_json_constant` blocks `NaN`/`Infinity`; `atomic_write_text` + `refuse_symlink` enforce `mkstemp` `0o600` (`mode=None` umask-masked for repo files) and symlink refusal |
| `Hard-Split Policy, Monty VM, Box & Marketplace Modules -> Host Filesystem & Network (policy/, sandbox/, memory/, model/)` | Extracted submodules across policy gates, CVE-2026-18830 `toolUse` guard, CodeAct/Monty callbacks, Box rendering, catalog/tarball unpacking, and provider `base_url`/discovery | All security controls preserved verbatim across monolith splits (`9d42559`..`dbba667`); 3-site `RejectCallerToolUseHook`, protected-path `Prompt` downgrades, home-only `trust_delegated`, Monty `os=None` & wrapper unwrapping, `follow_redirects=False` + HTTPS redirect allowlist, scoped `base_url`, Meta client arg isolation, bounded `5s`/`0`-retry discovery, and `scrub_credentials()` all verified live |
| `Restricted Modules & Upstream Boundary -> Credential/Budget Isolation (tests/cost/test_cost_context.py, strands_code_agent/)` | Pure/restricted split submodules (`entry/main`, `cost/`, `model/`, `dispatch/`, `loop/`) and upstream library preservation (`D-24`) | All `18` restricted modules (including newly split submodules) enforced free of `os.environ`/`os.getenv` tokens and unnegated enforcement vocabulary (`budget`/`enforce`/`quota`/`halt`); `strands_code_agent/` byte-identical to `ee42ea2` |

---

## Threat Register

Audited against Phase 23 Waves 1–6 (`9d42559`, `e2338c4`, `9c12993`, `925574f`, `fcf62da`, `17b3d9c`, `d394a56`, `4cc915b`), Phase 23 UAT fixes (`95d93cf`, `dbba667`, `217aba3`), security remediation commit (`67d65ff`), [platform_io.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/platform_io.py), [pyproject.toml](file:///home/csaba/repos/AWS/strands-code/pyproject.toml), [policy/core.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/policy/core.py), [policy/monty.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/policy/monty.py), [policy/codeact.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/policy/codeact.py), [policy/tool_use_guard.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/policy/tool_use_guard.py), [routing/transports.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/routing/transports.py), [dispatch/attachments.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/dispatch/attachments.py), [ui/completer.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/ui/completer.py), [sandbox/render.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/sandbox/render.py), [sandbox/doctor.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/sandbox/doctor.py), [sandbox/providers.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/sandbox/providers.py), [memory/_archive.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/memory/_archive.py), [memory/_github.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/memory/_github.py), [model/model_switch.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/model/model_switch.py), [model/discovery.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/model/discovery.py), [model/resolve.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/model/resolve.py), `23-UAT.md` (`5/5` passed), and ASVS Level 1 checks on `67d65ff` at `security_block_on: high`.

| Threat ID | Category | Component | Severity | Disposition | Mitigation | Status |
|-----------|----------|-----------|----------|-------------|------------|--------|
| `T-23-01` | CWD `.env` Auto-Load Credential Injection & Lazy Entry Bypass | [__init__.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/__init__.py), [platform_io.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/platform_io.py#L214-L259), [pyproject.toml](file:///home/csaba/repos/AWS/strands-code/pyproject.toml#L95-L146) | high | mitigate | `strands_code_cli/__init__.py` executes `disable_cwd_dotenv()` on first import and lazily resolves `main` via `__getattr__`; `95d93cf` activated `Entry package is composition-root-only` across all `11` non-entry subpackages/modules (`5 kept, 0 broken`) and eliminated the `loop.btw <-> loop.subagent` cycle. | closed |
| `T-23-02` | Hard-Split Security Control Drop (Policy Gates, CVE-2026-18830, Monty/CodeAct) | [policy/core.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/policy/core.py), [policy/tool_use_guard.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/policy/tool_use_guard.py), [policy/monty.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/policy/monty.py), [policy/codeact.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/policy/codeact.py) | high | mitigate | Live PoCs verified after monolith splits: protected `.agent/`/`.git/`/`.env*` & sensitive `~/.ssh`/`~/.aws` reads downgrade to `Prompt`, repo `trust_delegated = true` is ignored, unsafe `curl`/`git fetch ext::` flags fail `is_fetch_get`, 3-site `RejectCallerToolUseHook` + `validate_content_blocks` block multi-key/nested `toolUse`, Monty blocks `import os`, and `_codeact_shell_deny_candidates` unwraps `env`/`timeout`/`nohup`. | closed |
| `T-23-03` | Hard-Split Network/Sandbox Control Drop (`base_url`, Discovery, Box, Tarballs) | [model/provider_config.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/model/provider_config.py), [model/discovery.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/model/discovery.py), [model/resolve.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/model/resolve.py), [sandbox/render.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/sandbox/render.py), [memory/_github.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/memory/_github.py) | high | mitigate | `scoped_base_url` isolates `litellm/openrouter` vs `litellm/ollama`; `_validate_base_url` blocks creds/queries/Bidi/`file://`; `_meta_openai_client_args` clears org/project; discovery uses `5s`/`0`-retry caps; Box `policy.dw` enforces `forbid_box_config_write` + temporal `git push` + `.env` forbids while excluding `strands-box` from `[agent.filesystem].write`; `_validate_tarball_redirect_url` & `follow_redirects=False` guard marketplace HTTP. | closed |
| `T-23-04` | Non-Atomic / Symlink-Vulnerable Persistence or Non-Standard JSON `NaN`/`Infinity` | [platform_io.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/platform_io.py#L51-L197), [memory/_catalog.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/memory/_catalog.py), [memory/_lock.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/memory/_lock.py), [routing/transports.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/routing/transports.py) | medium | mitigate | Static scan confirmed zero unguarded raw `.write_text`/`.write_bytes`/`open('w')` writers in `strands_code_cli/` (only freshly staged `mkdtemp` extracts in `_archive.py`/`_catalog.py` and sandbox proxy in `diff_gate.py`); all `6` strict `json.loads` callers use `reject_json_constant`; zero `shell=True`, `eval`, `exec`, `pickle`, or unsafe `yaml.load` calls exist. | closed |
| `T-23-05` | Restricted-Module `os.environ` / Enforcement Vocabulary Drift Across Splits | [test_cost_context.py](file:///home/csaba/repos/AWS/strands-code/tests/cost/test_cost_context.py#L1058-L1140) | medium | mitigate | `test_no_budgets_or_enforcement_vocabulary` and `test_no_credential_persistence_sinks` cover all `18` restricted modules (including newly split `model/{history,discovery,resolve}`, `dispatch/{route_setup,model_picker,skills_cmd,memory_cmd,session_cmd}`, and `loop/{history,routing_hook,memory_review,metrics}`), verified clean. | closed |
| `T-23-06` | Upstream Fork Tampering (`D-24`) & Credential Scrubbing Regressions | [strands_code_agent/](file:///home/csaba/repos/AWS/strands-code/strands_code_agent), [cost_context.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/cost/cost_context.py) | medium | mitigate | `git diff ee42ea2 -- strands_code_agent/` is empty; `scrub_credentials()` redacts `sk-proj-*`, `ghp_*`, and `LLM_*` tokens; `test_has_unsafe_chars` & `test_platform_io.py` pass without relaxing existing protections. | closed |
| `T-23-07` | `has_unsafe_chars(..., allow_whitespace=True)` TAB (`\t`) Control-Char Regression | [platform_io.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/platform_io.py#L154-L192), [routing/transports.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/routing/transports.py#L89-L97), [policy/core.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/policy/core.py#L489-L495), [test_platform_io.py](file:///home/csaba/repos/AWS/strands-code/tests/test_platform_io.py#L138-L170) | **high** | mitigate | **Discovered & remediated in this audit (`67d65ff`):** `D-09` consolidation previously allowed `\t` whenever `allow_whitespace=True`, silently accepting `\t` in `read_env_api_key()`, `_resolve_monty_binary_path()`, `_has_unsafe_filename_chars()`, and `AtFileCompleter`. Added explicit opt-in `allow_tabs: bool = False` (defaulting `\t` to rejected unless `allow_tabs=True` in `_toml_rule_str`), tightened `read_env_api_key()` to `has_unsafe_chars(cleaned)`, dropped redundant `forbid_chars="\t"` workarounds in `doctor.py`/`providers.py`/`_archive.py`, and pinned all callers in `tests/test_platform_io.py`. | closed |
| `T-23-08` | Unintended `XDG_*` Relative-Path Fallback Acceptance in Strands Box Env Rendering | [sandbox/render.py](file:///home/csaba/repos/AWS/strands-code/strands_code_cli/sandbox/render.py#L42-L63) | low | accept | `_assign_xdg_env_vars()` inspects host `XDG_CONFIG_HOME` / `XDG_CACHE_HOME`: control characters raise `ValueError`, while non-absolute or refused-root values (`relative/path`, `/tmp`) are intentionally omitted from `[agent.env]` (failing safe rather than breaking host startup when an unrelated caller sets a non-absolute `XDG_*` var). | closed |

*Status: `open` · `closed`*
*Severity: `critical` > `high` > `medium` > `low` — only `open` threats at or above `workflow.security_block_on` (`high`) count toward `threats_open`*
*Disposition: `mitigate` (implementation verified) · `accept` (documented risk) · `transfer` (third-party)*

---

## Accepted Risks Log

| Risk ID | Threat Ref | Rationale | Accepted By | Date |
|---------|------------|-----------|-------------|------|
| `R-23-01` | `T-23-04` | `atomic_write_text()` defaults to `refuse_ancestors=1` (checking the target file and its immediate parent directory) for routine user config/cache files, while untrusted-path or deep-tree writers (`eval_reporting.py`, `sandbox/box.py`) explicitly pass `refuse_ancestors >= 2` / `max(2, len(parents))` or `refuse_symlink_under_roots()`. | secure-phase L1 audit | 2026-11-28 |
| `R-23-02` | `T-23-04` | Raw `dest.write_bytes(data)` in `memory/_archive.py:288` and `memory/_catalog.py:665` only writes into freshly created `mkdtemp` staging directories after path-traversal/symlink/size validation before verified atomic directory swap; `diff_gate.py:321` delegates to the sandbox proxy interface. | secure-phase L1 audit | 2026-11-28 |
| `R-23-03` | `T-23-08` | `_assign_xdg_env_vars()` omits relative or refused-root `XDG_CONFIG_HOME`/`XDG_CACHE_HOME` env vars from `[agent.env]` instead of aborting Box config generation, after validating all control characters via `_reject_control_chars()`. | secure-phase L1 audit | 2026-11-28 |

---

## Security Audit Trail

| Audit Date | Threats Total | Closed | Open | Run By |
|------------|---------------|--------|------|--------|
| 2026-11-28 | 8 | 8 | 0 | `gsd-secure-phase` ASVS L1 audit (discovered & remediated `T-23-07` HIGH `has_unsafe_chars(..., allow_whitespace=True)` `\t` regression across `platform_io.py`, `routing/transports.py`, `policy/core.py`, `sandbox/doctor.py`, `sandbox/providers.py`, `memory/_archive.py`, and `tests/test_platform_io.py` in `67d65ff`; verified live security PoCs blocked across Policy/`trust_delegated`/`is_fetch_get`, CVE-2026-18830 `toolUse`, Monty/CodeAct wrappers, `base_url`/Meta isolation, Box/Dogwood, marketplace redirects, and credential scrubbing; verified `uv lock --check` `Resolved 143 packages`, `ruff format --check` `186 files already formatted`, `ruff check` `All checks passed!`, `xenon --max-absolute B strands_code_cli tests scripts` exit `0`, `lint-imports` `Analyzed 77 files, 305 dependencies. Contracts: 5 kept, 0 broken.`, `git diff ee42ea2 -- strands_code_agent/` empty [`D-24`], `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q` `2188 passed, 20 deselected`, and `23-UAT.md` `5/5` passed) |

---

## Sign-Off

- [x] All threats have a disposition (`mitigate` / `accept` / `transfer`)
- [x] Accepted risks documented in Accepted Risks Log
- [x] `threats_open: 0` confirmed
- [x] `status: verified` set in frontmatter

**Approval:** verified 2026-11-28
