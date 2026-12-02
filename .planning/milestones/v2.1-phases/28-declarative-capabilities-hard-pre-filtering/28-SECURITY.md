---
phase: 28-declarative-capabilities-hard-pre-filtering
secured: 2026-12-02T04:48:30Z
head: 6e7f9f9
status: secured
asvs_level: 1
block_on: high
threats_total: 8
threats_closed: 8
threats_open: 0
unregistered_flags: 0
---

# Phase 28 Security Audit (`28-SECURITY.md`)

**Phase:** 28 — Declarative Capabilities & Hard Pre-Filtering (`ROUTE-06`, `ROUTE-07`)
**Audited `HEAD`:** `6e7f9f9` (includes `23e083a`, `3ed6bdd`, `9c127d9`, `490534b`, `a357699`, `6e7f9f9`)
**Verdict:** `SECURED` (`8/8` threats closed, `0` blocking/non-blocking open threats, `0` unregistered flags)
**ASVS Level:** `1` (`block_on: high`)

## Trust Boundaries Verified

1. **`~/.config/strands-code/model-capabilities.yaml` -> `model_capabilities.py` / `model_switch.py` / `routing/core.py`:** Symlinked file or parent (`max_ancestors=1`) raises `ValueError` via `refuse_symlink()`; unknown keys, non-bool flags, and malformed/empty `effort_levels` warn and skip without widening rules; YAML 1.1 `False` normalizes to `"off"`.
2. **Untrusted `@token` in `raw_ask` -> `inspect_turn_attachments()` -> `prepare_turn_prompt()`:** Pre-routing inspection uses `extract_at_tokens()`, `_load_read_policy()` (`PolicyConfig.load()` refusing symlinks on home and `.agent/policy.toml`), `_resolve_attachment_target()` (NUL check, `_refuse_token_symlinks()`, `confine()`, `refuse_symlink_under_roots()`, `_is_sensitive_read_path()`, `policy.core.decide("read", ...)`), and `os.lstat()` (`stat.S_ISREG`) with zero file-byte opens/reads (`ATTACHMENT_MAX_COUNT=8`, `ATTACHMENT_MAX_FILE_BYTES=4 MiB`, `ATTACHMENT_MAX_TOTAL_BYTES=16 MiB`). `raw_ask` is unmodified, and post-routing `prepare_turn_prompt()` remains authoritative fail-closed (`O_RDONLY | O_NOFOLLOW | O_NONBLOCK`, `os.fstat`, split `_unsupported_binary_names()`).
3. **Routed effort picks -> `validate_routed_effort()` / `_effort_supported_by_target()`:** `declared_effort_levels()` runs before `_harness_provider_supports_effort()`, closing the `prov_cfg is None -> True` Meta effort bypass and enforcing user `effort_levels` overrides, OpenAI family specs, and non-chat Meta exclusions (`()`).
4. **Repository architectural & hygiene invariants:** `strands_code_agent/` byte-identical to `ee42ea2` (`D-24`), restricted-module hygiene (`tests/cost/test_cost_context.py`), `lint-imports` (`5/5`), `xenon --max-absolute B` (`CC <= 10`), `ruff check` / `ruff format --check`, and `uv lock --check` all pass on `6e7f9f9`.

## STRIDE Threat Verification

| Threat ID | Category | Component | Severity | Disposition | Status | Verified Code Evidence (`HEAD` `6e7f9f9`) |
|-----------|----------|-----------|----------|-------------|--------|------------------------------------------|
| `T-28-01` | Tampering / Policy Bypass | `model/model_capabilities.py:_parse_effort_levels` | medium | mitigate | CLOSED | `model_capabilities.py:46-48,216,247-352` (`refuse_symlink`, `_MATCH_KEYS`/`_ENTRY_KEYS`, strict `bool`, `VALID_EFFORT_LEVELS`, YAML 1.1 `False -> "off"`, warn+skip on invalid); `tests/model/test_model_capabilities.py:178-255`. |
| `T-28-02` | Denial of Service / Unhandled Provider Error | `model/history.py:convert_history`, `model/model_switch.py` | medium | mitigate | CLOSED | `model_switch.py:379-410` (`supports_images`, `supports_documents`, `supports_media`); `history.py:283-335,398-410,525-530` (`_block_modality_allowed`, `convert_history`, `prepare_resumed_history`); `attachments.py:627-670` (`_unsupported_binary_names`); `loop/btw.py:199-297,672-680`. |
| `T-28-03` | Architectural / Restricted-Module Drift | `model/*`, `cost/cost_context.py` | low | mitigate | CLOSED | `model_capabilities.py:19-28` leaf-only imports; `lint-imports` `5/5`; `tests/cost/test_cost_context.py` restricted-module checks passed. |
| `T-28-04` | Information Disclosure / Traversal | `dispatch/attachments.py:inspect_turn_attachments` | high | mitigate | CLOSED | `attachments.py:76-81,343-429,644-769` + `policy/core.py:316-317` (symlink refusal on `policy.toml` & `@file` intermediate/leaf paths, confinement, sensitive-path & read-policy checks, `os.lstat` `S_ISREG`, fail-soft pre-routing, fail-closed post-routing `prepare_turn_prompt()`). |
| `T-28-05` | Denial of Service (Oversized / Many Files) | `dispatch/attachments.py:_stat_regular_within_bounds` | medium | mitigate | CLOSED | `attachments.py:674-749` (`ATTACHMENT_MAX_FILE_BYTES`, `ATTACHMENT_MAX_TOTAL_BYTES`, `ATTACHMENT_MAX_COUNT` counting valid regular targets only per `a357699`, zero file opens/reads); `tests/ui/test_attachments.py:696-931`. |
| `T-28-06` | Tampering / Validation Bypass | `routing/core.py:_effort_supported_by_target` | high | mitigate | CLOSED | `routing/core.py:546,582,714,955-976`, `model_switch.py:413-431`, `loop/routing_hook.py:245,423,487,538` (`declared_effort_levels()` checked before `_harness_provider_supports_effort()`, `490534b` non-chat Meta `()` closure). |
| `T-28-07` | Denial of Service (Wasted RTTs / Media/Context Crash) | `routing/core.py:decide`, `loop/routing_hook.py` | medium | mitigate | CLOSED | `routing/core.py:826-922`, `loop/routing_hook.py:123-156,337-372,660-698`, `loop/core.py:190-198,1040-1052` (modality + 80% `AUTO_COMPACT_PCT` filter before `build_model_question()`, fail-open when `window_for()` is `None`, 1-survivor `_decide_single_candidate()`, 0-survivor `engine="filter"` hold). |
| `T-28-08` | Architectural / Restricted-Module Drift | `loop/*`, `dispatch/attachments.py`, `routing/core.py`, `strands_code_agent/` | low | mitigate | CLOSED | All repo tests, `tests/rig/`, `tests/cost/test_cost_context.py`, `ruff`, `xenon`, `lint-imports`, `uv lock --check`, and `D-24` passed on `6e7f9f9`. |

## Live Verification Gates (`HEAD` `6e7f9f9`)

- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q` -> `2352 passed, 20 deselected, 1129 warnings in 68.04s (0:01:08)`
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/rig/ tests/cost/test_cost_context.py -q` -> `154 passed, 2 warnings in 10.64s`
- `uv run --group dev ruff check strands_code_cli tests scripts` -> `All checks passed!`
- `uv run --group dev ruff format --check strands_code_cli tests scripts` -> `186 files already formatted`
- `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts` -> exited `0` (`CC <= 10`)
- `uv run --group dev lint-imports` -> `Analyzed 77 files, 312 dependencies. Contracts: 5 kept, 0 broken.`
- `uv lock --check` -> `Resolved 143 packages in 2ms`
- `test -z "$(git diff ee42ea2 -- strands_code_agent/)"` -> exited `0` (`D-24` intact)

## Unregistered Flags

None.

## Accepted Risks

None.
