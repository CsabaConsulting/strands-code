---
phase: 28
slug: declarative-capabilities-hard-pre-filtering
status: validated
nyquist_compliant: true
wave_0_complete: true
created: 2026-12-01
updated: 2026-12-01
---

# Phase 28 — Validation Strategy

> Per-phase Nyquist validation contract for Waves 1–2 (`ROUTE-06`, `ROUTE-07`).

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | `pytest` (`9.2.0`+ in `.venv`), `import-linter>=2.17`, `radon` / `xenon`, `ruff>=0.17.1` |
| **Config file** | `pyproject.toml` (`[tool.pytest.ini_options]`, `[tool.ruff]`, `[tool.importlinter]`) |
| **Quick run command** | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/model/ tests/ui/test_attachments.py tests/routing/test_routing.py tests/loop/test_loop_routing.py tests/loop/test_btw.py tests/cost/test_cost_context.py -q` |
| **Full suite command** | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q && HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/rig/ tests/cost/test_cost_context.py -q` |
| **Static gates command** | `uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports && uv lock --check && test -z "$(git diff ee42ea2 -- strands_code_agent/)"` |
| **Estimated runtime** | ~15 seconds (targeted Phase 28 suite), ~70 seconds (full `tests/` + `tests/rig/` + static CI gates) |

---

## Sampling Rate

- **After every task commit:** Run the targeted `pytest` command for the task's modified modules plus `ruff check`, `xenon --max-absolute B`, and `lint-imports`.
- **After Wave 1 (`28-01`, `28-02` parallel):** Confirm `ROUTE-06` capability/override/history/limit suites and `ROUTE-07` zero-file-read `inspect_turn_attachments()` suite + restricted-module hygiene pass cleanly before Wave 2 (`28-03`).
- **After Wave 2 (`28-03`):** Run full `tests/` + `tests/rig/` + `tests/cost/test_cost_context.py` + all static CI gates (`ruff check`, `ruff format --check`, `xenon --max-absolute B`, `lint-imports`, `uv lock --check`, `D-24`).

---

## Per-Task Verification Map

| Task ID | Plan | Wave | Requirement | Decision Ref | Automated Command | Status |
|---|---|---|---|---|---|---|
| 28-01-T1 | 28-01 | 1 | ROUTE-06 | D-01 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/model/ tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli/model strands_code_cli/cost/cost_context.py && uv run --group dev xenon --max-absolute B strands_code_cli/model strands_code_cli/cost/cost_context.py && uv run --group dev lint-imports` | ✅ green |
| 28-01-T2 | 28-01 | 1 | ROUTE-06 | D-01 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/model/ tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports && test -z "$(git diff ee42ea2 -- strands_code_agent/)"` | ✅ green |
| 28-02-T1 | 28-02 | 1 | ROUTE-07 | D-02 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ui/test_attachments.py tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli/dispatch/attachments.py && uv run --group dev xenon --max-absolute B strands_code_cli/dispatch/attachments.py && uv run --group dev lint-imports` | ✅ green |
| 28-02-T2 | 28-02 | 1 | ROUTE-07 | D-02 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ui/test_attachments.py tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports && test -z "$(git diff ee42ea2 -- strands_code_agent/)"` | ✅ green |
| 28-03-T1 | 28-03 | 2 | ROUTE-06, ROUTE-07 | D-01, D-03, D-04, D-05 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/routing/test_routing.py tests/loop/test_loop_routing.py tests/loop/test_btw.py tests/ui/test_attachments.py tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli/routing/core.py strands_code_cli/dispatch/attachments.py strands_code_cli/loop/routing_hook.py strands_code_cli/loop/core.py strands_code_cli/loop/btw.py && uv run --group dev xenon --max-absolute B strands_code_cli/routing/core.py strands_code_cli/dispatch/attachments.py strands_code_cli/loop/routing_hook.py strands_code_cli/loop/core.py strands_code_cli/loop/btw.py && uv run --group dev lint-imports` | ✅ green |
| 28-03-T2 | 28-03 | 2 | ROUTE-06, ROUTE-07 | D-01..D-05 | `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q && HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/rig/ tests/cost/test_cost_context.py -q && uv run --group dev ruff check strands_code_cli tests scripts && uv run --group dev ruff format --check strands_code_cli tests scripts && uv run --group dev xenon --max-absolute B strands_code_cli tests scripts && uv run --group dev lint-imports && uv lock --check && test -z "$(git diff ee42ea2 -- strands_code_agent/)"` | ✅ green |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Wave 0 Requirements

Existing infrastructure covers all static, unit, rig, and restricted-module hygiene test tooling (`uv sync --locked --all-extras --group dev`).

---

## Validation Sign-Off

- [x] All tasks have `<automated>` verify commands
- [x] Sampling continuity: no 3 consecutive tasks without automated verification
- [x] `28-01`, `28-02`, and `28-03` executed and all regression tests pass after final edit
- [x] `ruff check`, `ruff format --check`, `xenon --max-absolute B`, `lint-imports` (`5/5`), `uv lock --check`, and `D-24` green
- [x] **Approval:** ✅ approved

---

## Audit Log

**Audited:** 2026-12-01 (against Phase 28 `HEAD` `48f51d9`, covering `28-01`..`28-03` plus UAT fixes `490534b` & `a357699`)
**Scope:** Requirements `ROUTE-06`, `ROUTE-07`, locked decisions `D-01`..`D-05`, and all 10 modified `strands_code_cli/` modules (`cost/cost_context.py`, `model/{model_capabilities,model_switch,resolve,history}.py`, `dispatch/attachments.py`, `routing/core.py`, `loop/{routing_hook,core,btw}.py`).

### Nyquist Coverage Gaps Found & Filled (Tests Only)

1. **`tests/model/test_model_switch.py` (`TestPhase28SplitModalitiesAndDeclaredEffort.test_two_rule_file_order_video_modality_and_bedrock_resume_split`):** Added coverage for two-rule file-order override precedence (`media=False` rule preceding `images=True` rule), enabling `documents=True` on `meta/muse-spark-1.3`, `video` block modality splitting (`images_ok=True, documents_ok=False` vs `images_ok=False, documents_ok=True`), and `prepare_resumed_history()` converting `document` blocks on a Bedrock target with `documents=False` instead of short-circuiting.
2. **`tests/ui/test_attachments.py` (`TestInspectTurnAttachments.test_inspect_dedupes_repeated_tokens_skips_fifo_and_image_false_override`):** Added coverage for duplicate `@token` deduplication (`target in seen` within `ATTACHMENT_MAX_COUNT` so `estimated_text_tokens` is counted once), non-regular FIFO (`os.mkfifo`) skipping in `_stat_regular_within_bounds()`, and inverse `images=False, documents=True` override rejection in `prepare_turn_prompt()` (`"image" in block and not img_ok` branch of `_unsupported_binary_names()`).
3. **`tests/routing/test_routing.py` (`TestPhase28MetaEffortAndHardPreFilter.test_decide_partial_filtering_multi_reason_hold_and_off_precedence`, `test_meta_none_and_non_chat_and_override_no_thinking`):** Added coverage for partial filtering leaving `>= 2` survivors (`3 -> 2` passing strictly surviving subset to `build_model_question`), combined multi-reason zero-survivor diagnostic joining (`image; document; context`), tiny-token `~1k` floor, `"off"` precedence over `"filter"`, and `_effort_supported_by_target()` edge cases (`"none"` rejected on Meta Muse, non-chat `meta/llama-3-8b` rejecting `"high"` / accepting `"off"`, and `"auto"`/`"off"` preserved alongside user `effort_levels` overrides).
4. **`tests/loop/test_loop_routing.py` (`TestPhase28PreTurnFiltering.test_route_pre_turn_scan_false_raw_none_and_filter_hold_does_not_pause`, `test_run_routed_attachment_turn_wires_raw_text_and_scan_flag`):** Added direct coverage for `routing.is_paused() is False` after a `"filter"` hold, `_route_pre_turn(..., scan_attachments=False)` ignoring `@file` attachments, `raw_text=None` fallback to `ask_text`, and `loop/core.py:_run_routed_attachment_turn()` forwarding `raw_text=text` and `scan_attachments=scan_attachments` to `_route_pre_turn()`.
5. **`tests/loop/test_btw.py` (`TestPhase28BtwContextFilterAndSplitMedia.test_fork_btw_history_splits_nested_tool_result_without_mutating_input`):** Added coverage for nested `image` + `document` split conversion inside `toolResult['content']` in `fork_btw_history()` without mutating caller input.

### Observed Post-Edit Verification Results

- Targeted Phase 28 suite (`HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/model/ tests/ui/test_attachments.py tests/routing/test_routing.py tests/loop/test_loop_routing.py tests/loop/test_btw.py tests/cost/test_cost_context.py -q`): `744 passed, 7 deselected, 17 warnings in 21.52s` (exit `0`).
- Full default suite (`HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q`): `2359 passed, 20 deselected, 1129 warnings in 66.84s` (exit `0`).
- Rig & restricted-module hygiene (`HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/rig/ tests/cost/test_cost_context.py -q`): `154 passed, 2 warnings in 9.02s` (exit `0`).
- `uv run --group dev ruff check strands_code_cli tests scripts`: `All checks passed!` (exit `0`).
- `uv run --group dev ruff format --check strands_code_cli tests scripts`: `186 files already formatted` (exit `0`).
- `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts`: exited `0` (`CC <= 10`).
- `uv run --group dev lint-imports`: `Analyzed 77 files, 312 dependencies. Contracts: 5 kept, 0 broken.` (exit `0`).
- `uv lock --check`: `Resolved 143 packages in 2ms` (exit `0`).
- `test -z "$(git diff ee42ea2 -- strands_code_agent/)"`: exited `0` (`D-24` intact).
