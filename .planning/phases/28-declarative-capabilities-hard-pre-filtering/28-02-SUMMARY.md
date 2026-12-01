---
phase: 28-declarative-capabilities-hard-pre-filtering
plan: "02"
subsystem: dispatch
tags: [attachments, pre-routing, zero-file-read, lstat, policy, modality]
requires: []
provides:
  - "`TurnAttachmentSignals(has_images, has_documents, estimated_text_tokens)` frozen dataclass in `strands_code_cli/dispatch/attachments.py` (`D-02`, `ROUTE-07`)"
  - "Zero-file-read `inspect_turn_attachments()` and helpers (`_stat_regular_within_bounds()`, `_classify_inspected_target()`, `_collect_inspected_signals()`) reusing `extract_at_tokens()`, `_load_read_policy()`, `effective_roots()`, and `_resolve_attachment_target()` (`D-02`, `ROUTE-07`)"
  - "Unit & adversarial tests in `tests/ui/test_attachments.py` (`TestInspectTurnAttachments`) proving zero `open`/`os.open`/`read_bytes`/`read_text` calls, image/doc/text classification, bounds enforcement, and fail-soft safety"
affects:
  - strands_code_cli/dispatch/attachments.py
  - tests/ui/test_attachments.py
tech-stack:
  added: []
  patterns:
    - "Pre-routing `@file` inspection using `os.lstat()` (`S_ISREG`), extension maps (`IMAGE_EXT_FORMATS`, `BINARY_DOC_EXT_FORMATS`), and `st_size // 4` text token estimation with zero file-byte reads"
    - "Fail-soft pre-routing skip on unreadable policy, symlinks, sensitive paths, outside-workspace targets, non-regular files, and attachment byte/count caps so post-routing `prepare_turn_prompt()` remains authoritative"
key-files:
  created:
    - .planning/phases/28-declarative-capabilities-hard-pre-filtering/28-02-SUMMARY.md
  modified:
    - strands_code_cli/dispatch/attachments.py
    - tests/ui/test_attachments.py
decisions:
  - "Extracted `_collect_inspected_signals()` helper from `inspect_turn_attachments()` so both functions remain well below `xenon --max-absolute B` (`CC = 8` and `CC = 6`, respectively)"
requirements-completed:
  - ROUTE-07
status: complete
completed: "2026-12-01T23:37:40Z"
---

# Phase 28 Plan 02: Zero-File-Read `inspect_turn_attachments()` (`ROUTE-07`, `D-02`) Summary

Implemented deterministic, zero-file-read pre-routing `@file` inspection (`TurnAttachmentSignals` + `inspect_turn_attachments()`) in [strands_code_cli/dispatch/attachments.py](../../../strands_code_cli/dispatch/attachments.py) with unit and adversarial coverage in [tests/ui/test_attachments.py](../../../tests/ui/test_attachments.py), keeping `CC <= 8`, restricted-module hygiene, `lint-imports` (`5/5`), and `D-24` intact.

## Summary of Changes
- **Zero-File-Read Attachment Signals (`D-02`, `ROUTE-07`, `T-28-04`, `T-28-05`):**
  - Added frozen dataclass `TurnAttachmentSignals(has_images: bool = False, has_documents: bool = False, estimated_text_tokens: int = 0)` in [strands_code_cli/dispatch/attachments.py](../../../strands_code_cli/dispatch/attachments.py).
  - Added `_stat_regular_within_bounds(target, total_bytes)` using `os.lstat(target)` + `stat.S_ISREG(st.st_mode)` to allow `0`-byte regular files while skipping non-regular files, negative sizes, files exceeding `ATTACHMENT_MAX_FILE_BYTES`, and cumulative sizes exceeding `ATTACHMENT_MAX_TOTAL_BYTES`.
  - Added `_classify_inspected_target(target, total_bytes)` classifying suffixes against `IMAGE_EXT_FORMATS` and `BINARY_DOC_EXT_FORMATS`, and estimating `file_size // 4` tokens for non-binary/text attachments without opening file contents.
  - Added `_collect_inspected_signals()` and `inspect_turn_attachments(raw_ask, *, cwd=None, scan_attachments=True)` reusing `extract_at_tokens()`, `_load_read_policy()`, `effective_roots()`, and `_resolve_attachment_target()`, enforcing `ATTACHMENT_MAX_COUNT`, failing soft on policy/target errors, and never mutating `raw_ask`.
- **Unit & Adversarial Test Suite (`tests/ui/test_attachments.py`):**
  - Added `TestInspectTurnAttachments.test_inspect_detects_images_docs_and_text_without_file_reads` monkeypatching `builtins.open`, `os.open`, `Path.read_bytes`, and `Path.read_text` to raise `AssertionError` if invoked, verifying image (`.png`/`.jpg`/`.webp`), document (`.pdf`/`.docx`/`.xlsx`), combined, and text token estimates with `raw_ask` unchanged.
  - Added `TestInspectTurnAttachments.test_inspect_respects_bounds_and_fail_soft_on_symlinks_and_sensitive_paths` verifying `scan_attachments=False`, `0`-byte regular files, non-file/missing tokens, symlinked targets, `.env` / `~/.ssh/id_rsa`, `[[deny]]` rules, `> ATTACHMENT_MAX_FILE_BYTES`, and `> ATTACHMENT_MAX_COUNT` cap with deduplication.
  - Added `TestInspectTurnAttachments.test_inspect_respects_total_bytes_cap_directory_outside_and_broken_policy` verifying `ATTACHMENT_MAX_TOTAL_BYTES`, directories, `..` / outside-workspace traversal, and symlinked `.agent/policy.toml` fail-soft behavior.

## Deviations from Plan
- **Helper Extraction for `xenon` Rank B (`[Rule 2 - Static Gate Compliance]`):** Extracting `_collect_inspected_signals()` (`CC = 8`) from `inspect_turn_attachments()` (`CC = 6`) resolved an initial `xenon` rank C on the combined loop without changing any behavior.
- **Parallel Workspace Formatting Observation:** In the repo-wide `ruff format --check strands_code_cli tests scripts` run, `strands_code_cli/model/history.py` and `strands_code_cli/model/model_capabilities.py` (in parallel plan `28-01`'s workspace scope) were flagged as unformatted; per parallel isolation constraints, only `28-02` files were formatted and verified.

## Verification
- `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ui/test_attachments.py tests/cost/test_cost_context.py -q` -> `127 passed, 2 warnings in 8.96s`
- `uv run --group dev ruff check strands_code_cli/dispatch/attachments.py tests/ui/test_attachments.py` -> `All checks passed!`
- `uv run --group dev ruff format --check strands_code_cli/dispatch/attachments.py tests/ui/test_attachments.py` -> `2 files already formatted`
- `uv run --group dev xenon --max-absolute B strands_code_cli/dispatch/attachments.py tests/ui/test_attachments.py` -> exited `0` (all new symbols `<= B (8)`)
- `uv run --group dev lint-imports` -> `Contracts: 5 kept, 0 broken.`
- `test -z "$(git diff ee42ea2 -- strands_code_agent/)"` -> exited `0` (`D-24` preserved)

## Self-Check: PASSED
