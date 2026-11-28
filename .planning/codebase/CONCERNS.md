---
last_mapped_commit: fcf62da
last_mapped_at: 2026-11-28
---
# Codebase Concerns & Boundary Register

**Analysis Date:** 2026-11-28

## Resolved `v1.0` / Early-`v2.0` Risks

- **Circular import graph across CLI packages:** Resolved in Phase 23 (`STRUCT-02`) by moving 9 cross-layer modules into a strict 7-layer DAG enforced in CI by 5 `import-linter` contracts (`5 kept, 0 broken`).
- **Monolith & high-complexity bloat (`loop/core.py`, `dispatch/core.py`, `routing/core.py`, `marketplace.py`, `model_switch.py`, `box.py`):** Split into focused single-purpose submodules in Phase 23 with zero facade shims, retiring `agent.model.generate`, `_LEGACY_TRACE_LABELS`, legacy transport aliases, `Bedrock_SETUP_POINTER`, and `maybe_auto_compact()` (reconciled onto harness `ContextManager` via `context_manager="auto"`). Repo-wide CI gate tightened from `xenon --max-absolute C` (`CC <= 20`) to `xenon --max-absolute B` (`CC <= 10`).
- **In-process Python REPL tampering (`smolagents`):** Replaced across all 3 CLI sites (`main`, `CodeactStint`, `/btw` + `subagent`) in Phase 20 with process/memory-isolated `MontyPythonInterpreter` (`pydantic-monty`) + deterministic worker teardown. (`smolagents` remains untouched inside `strands_code_agent/` per `D-24`.)
- **Duplicated unsafe-char, prompt, and persistence helpers:** Consolidated onto `platform_io.py` (`has_unsafe_chars`, `atomic_write_text`, `refuse_symlink`, `reject_json_constant`) and `ui/output.py` (`prompt_inline`) / `ui/console.py` / `model/provider_id.py` (`provider_of`) in Phases 19.1, 19.2, and 23 (`D-09`).

## Inherited Library Boundary (`D-24`)

- **`strands_code_agent/` remains unmodified upstream code:** Known upstream quirks inside `strands_code_agent/` (e.g., `tools.append(python_repl_tool)` in `code_agent.py`, `DEFAULT_CODE_AGENT_CALLBACK_HANDLER` shared singleton, uncleaned `tmp_dir`, `solution_user_agent` import hook) are intentionally left untouched on `main` (`git diff ee42ea2 -- strands_code_agent/` empty) so `upstream/main` merges stay conflict-free. CLI execution never relies on `SandboxedPythonInterpreter` (`MontyPythonInterpreter` + `PolicyGateHandler` + `ContextManager` wrap the CLI layer instead).

## Active Upstream Bridges (Tracked for Retirement)

Tracked in `docs/upstream/` and `.planning/STATE.md`:
1. **`strands-agents/harness-sdk#6510` (Gemini 2.5 thinking guard):** Retire `configure_gemini_for_model()` workaround once upstream handles `gemini-2.5` `thinking_budget` and `gemini_tools` compatibility.
2. **`strands-agents/harness-sdk#6521` (Meta Model API / Muse):** Retire `model/resolve.py:build_meta_model()` adapter & curated fallback once upstream adds native `"meta"` in `strands_harness.models._PROVIDERS` (`upstream_supports_meta()` auto-retires).
3. **`strands-agents/harness-sdk#6522` / PR `#6525` (OpenAI / Mantle effort clamping):** Retire `configure_openai_for_model()` bridge once upstream `_openai_levels` releases (keep `bedrock-mantle/openai.*` covered upstream or locally).
4. **`strands_code_cli/loop/subagent.py` (custom subagent wrapper):** Retire custom `make_subagent` wrapper once upstream `build_default_subagent` natively supports dynamic parent `model` reads and post-init CLI hooks (`RejectCallerToolUseHook`, `PolicyGateHandler`, Monty cleanup).

## Deferred `v2.1+` Scope (Intentional Non-Goals in `v2.0`)

- `SKILL-04` (MCP server config via `create_harness(mcp_servers=...)`)
- `LOOP-05` (Non-interactive headless / JSON output mode — ensure `RejectCallerToolUseHook` + `validate_content_blocks` reject caller-supplied `"toolUse"` blocks per CVE-2026-18830)
- `TOOL-06` (`/copy` session export)
- `MODE-03` / `REVIEW-02` (Fast/thorough effort presets & headless CI review)

---
*Concerns resynced for v2.0 Phase 23: 2026-11-28*
