---
status: complete
phase: 23-v2-0-structural-review-hygiene
source:
  - .planning/phases/23-v2-0-structural-review-hygiene/23-01-SUMMARY.md
  - .planning/phases/23-v2-0-structural-review-hygiene/23-02-SUMMARY.md
  - .planning/phases/23-v2-0-structural-review-hygiene/23-03-SUMMARY.md
  - .planning/phases/23-v2-0-structural-review-hygiene/23-04-SUMMARY.md
  - .planning/phases/23-v2-0-structural-review-hygiene/23-05-SUMMARY.md
  - .planning/phases/23-v2-0-structural-review-hygiene/23-06-SUMMARY.md
  - .planning/phases/23-v2-0-structural-review-hygiene/23-VERIFICATION.md
started: 2026-11-29T00:25:00Z
updated: 2026-11-29T00:48:00Z
---

## Current Test

[testing complete — 5/5 passed on `dbba667`]

## Tests

### 1. Strict 7-Layer DAG, 5 `import-linter` Contracts & Lazy Package Entry
expected: `lint-imports` enforces all 5 active contracts (`0` skipped, `0` broken), zero runtime module/package cycles exist across `strands_code_cli/` (including deferred imports), `strands_code_cli/__init__.py` loads `main` lazily while blocking CWD `.env` loading via `disable_cwd_dotenv()`, and CLI startup succeeds cleanly.
result: pass
evidence: |
  Verified `95d93cf`:
  - Fixed Test 1 pre-check gaps in `95d93cf`: replaced `source_modules = ["strands_code_cli"]` in `pyproject.toml` (`Entry package is composition-root-only`) with the 11 explicit non-entry modules (`loop`, `dispatch`, `sandbox`, `routing`, `model`, `policy`, `memory`, `cost`, `session`, `ui`, `platform_io`); moved `fresh_tools_for_delegate()` from `loop/btw.py` to `policy/monty.py` (re-exported in `sandbox/monty.py`), imported directly in `loop/subagent.py`, and replaced the deferred `loop.subagent` import in `loop/btw.py` with top-level import.
  - `uv run --group dev lint-imports --verbose`: `Analyzed 77 files, 305 dependencies. Contracts: 5 kept, 0 broken.` with zero `Skipping overlapping modules` warnings and active scanning of all 11 subpackages against `strands_code_cli.entry` (synthetic `loop.core -> entry.first_run` check returns `kept=False`).
  - AST graph across all 77 files in `strands_code_cli/` (incl. deferred imports): `Module cycles: []`, `Package cycles: []`, 0 dynamic imports, 0 non-shim `sandbox.monty` callers, 11 subpackage `__init__.py` files contain docstrings only, only `strands_code_cli/__init__.py` imports `entry.main` at runtime.
  - Subprocess probe in temp dir with poisoned `.env` (`OPENAI_API_KEY`/`AWS_ACCESS_KEY_ID` canaries): lazy `__getattr__` on `strands_code_cli` avoids eager `entry.main`/`typer`/`boto3`, raises `AttributeError` on unknown attrs, `disable_cwd_dotenv()` blocks `dotenv.load_dotenv()`, `strands-code --help` and `strands-code box --help` exit `0`.
  - Post-fix CI & unit checks on `95d93cf`: `ruff check`, `ruff format --check` (186 files), `xenon --max-absolute B strands_code_cli tests scripts`, `pytest tests/loop/test_btw.py tests/entry/test_subagent.py tests/sandbox/test_monty.py tests/cost/test_cost_context.py -q` (`175 passed, 1 deselected`), and `git diff ee42ea2 -- strands_code_agent/` empty.

### 2. Zero-Facade Hard Splits of All 6 Monoliths & Restricted-Module Hygiene
expected: All 6 oversized monoliths (`loop/core.py`, `dispatch/core.py`, `routing/core.py`, `memory/marketplace.py`, `model/model_switch.py`, `sandbox/box.py`) are hard-split with zero re-export facades, and restricted modules contain zero `os.environ`/`os.getenv` tokens or unnegated enforcement vocabulary.
result: pass
evidence: |
  Verified on `95d93cf`:
  - Monolith LOC: `loop/core.py` 1,447 (was 3,188), `dispatch/core.py` 318 (was 2,911), `routing/core.py` 906 (was 2,297), `memory/marketplace.py` 544 (was 2,243), `model/model_switch.py` 487 (was 2,057), `sandbox/box.py` 369 (was 1,776); zero files in `strands_code_cli/` exceed 1,500 LOC.
  - AST zero-facade check across all 6 split monoliths and all 23 extracted submodules: 0 `as`-re-exports, 0 `__all__` sibling re-exports, 0 unused sibling imports.
  - Isolated-import probe across all 77/77 modules in `strands_code_cli/`: 0 failures.
  - Zero `monkeypatch.setattr(..., raising=False)` masking stale attribute paths across `tests/`.
  - Restricted-module hygiene (`tests/cost/test_cost_context.py:1058-1140`): all 18 restricted modules (including extracted `model/`, `dispatch/`, `loop/` split submodules) covered and passing (`2 passed`), and repo-wide regex sweep across `entry/main.py`, `cost/`, `model/`, `dispatch/`, and `loop/` confirmed 0 `os.environ`/`os.getenv`/`nonempty_env` tokens outside deliberate env leaves (`model/credentials.py`, `cost/live_pricing.py`) and 0 unnegated `budget`/`enforce`/`quota`/`halt` substrings.

### 3. Repo-Wide `CC <= 10` (`xenon --max-absolute B`), CI Gate Parity & `D-09` DRY Consolidation
expected: Every function in `strands_code_cli/`, `tests/`, and `scripts/` passes `xenon --max-absolute B` (`CC <= 10`), `.github/workflows/gates.yml` enforces `xenon --max-absolute B`, and `D-09` single-source DRY leaves (`platform_io`, `model/provider_id.py`, `ui/output.py`, etc.) eliminate duplicated helpers.
result: pass
evidence: |
  Verified `dbba667`:
  - Fixed Test 3 minor `D-09` DRY leftover in `dbba667`: consolidated `cost/live_pricing.py` onto `platform_io.REGION_RE` and `platform_io.APP_CONFIG_DIR_NAME`, consolidated `loop/core.py` cache dir onto `APP_CONFIG_DIR_NAME`, and aligned `sandbox/providers.py` onto `REGION_RE.fullmatch()`.
  - `uv run --group dev radon cc -s -n C strands_code_cli tests scripts`: empty (0 functions > CC 10).
  - `uv run --group dev xenon --max-absolute B strands_code_cli tests scripts`: exit `0`.
  - `.github/workflows/gates.yml:13-19`: runs `uv sync --locked --all-extras`, `pytest`, `ruff check`, `ruff format --check`, `xenon --max-absolute B strands_code_cli tests scripts`, `lint-imports`, and legacy-knowledge guard.
  - DRY & boundary sweep: single `unicodedata.category` check (`platform_io.py:166`), all 6 strict `json.loads(..., parse_constant=reject_json_constant)` sites unified, zero `_REGION_RE` or `user_*_dir("strands-code")` leftovers in `strands_code_cli/`, `has_unsafe_chars` rejects NUL/C0/C1/Bidi/ZWSP/BOM/UTF-16 surrogates/`\u2028`/`\u2029` while permitting safe emoji (`🚀`), `reject_json_constant` rejects `NaN`/`Infinity`/`-Infinity`, and `provider_of` normalizes all providers.
  - Post-fix CI & unit checks on `dbba667`: `ruff check`, `ruff format --check` (186 files), `xenon --max-absolute B`, `lint-imports` (5/5 kept), `pytest tests/cost/test_live_pricing.py tests/cost/test_cost_context.py tests/loop/ tests/sandbox/test_box.py -q` (`405 passed, 2 deselected`), and `git diff ee42ea2 -- strands_code_agent/` empty.

### 4. Auto-Compaction Reconciliation (`ContextManager`), Dead `v1.0` Shim Sweep & Behavioral Regression Check
expected: `entry/main.py` delegates auto-compaction to harness `ContextManager` (`context_manager="auto"`), `maybe_auto_compact()` and retired `v1.0` shims (`_LEGACY_TRACE_LABELS`, `agent.model.generate`, `routing/core.py` transport aliases, `Bedrock_SETUP_POINTER`) are removed, and `/compact` + `/context` + existing behavior work cleanly.
result: pass
evidence: |
  Verified on `dbba667`:
  - Real `create_harness(context_manager="auto")` (`entry/main.py:297`) attaches `ConversationManager._on_before_model_call_threshold` on `BeforeModelCallEvent`; sibling `build_btw_agent(context_manager="auto")` builds an isolated `Agent` with a distinct hook registry; `loop/subagent.py:281-282` replaces stateful `ContextManager` instances with `defaults.DEFAULT_CONTEXT_MANAGER` per child.
  - Repo-wide grep across `strands_code_cli/`, `tests/`, and `scripts/` confirmed 0 live references to `maybe_auto_compact`, `model.generate`, `_LEGACY_TRACE_LABELS`, `Bedrock_SETUP_POINTER`, `AUTO_COMPACT_THRESHOLD`, or `_SUMMARY_MARKER` (only negative assertions in `test_model_switch.py` and `test_cost_context.py`), and `routing/core.py` has no dead transport alias facades.
  - `model_summarize()` matches `extractive_summarize()` directly; `compact_messages()` shrinks `8 -> 5` messages while preserving `SUMMARY_MARKER` across `convert_history("anthropic/claude-sonnet-5-5", "openai/gpt-6.2-sol")`.
  - Live `dispatch()` smoke across 12 slash commands spanning all split submodules (`/help`, `/help review`, `/context`, `/cost`, `/policy`, `/mode`, `/codeact`, `/diff`, `/route`, `/memory`, `/skills`, `/compact`) returned `action="reply"`, and `uv run python scripts/evals/driver.py --offline` passed `7/7`.

### 5. Documentation, Codebase Map Resync, `D-24` Upstream Boundary & Full Gate Sweep
expected: `README.md`, `AGENTS.md`, `GEMINI.md`, `.planning/INVARIANTS.md`, all 7 `.planning/codebase/*` docs, `PROJECT.md`, and `ROADMAP.md` match shipped `v2.0`, `strands_code_agent/` has empty diff against `ee42ea2` (`D-24`), and all tests and CI gates pass.
result: pass
evidence: |
  Verified on `dbba667`:
  - Doc & path audit across all 16 docs (`README.md`, `AGENTS.md`, `GEMINI.md`, `docs/QUICKSTART.md`, `docs/ROUTING.md`, `scripts/evals/README.md`, `.planning/INVARIANTS.md`, `.planning/PROJECT.md`, `.planning/ROADMAP.md`, and all 7 `.planning/codebase/*.md` files): 0 missing `strands_code_cli/*.py` references, 0 missing brace-expanded module references, and 0 stale `xenon C` / `CC <= 20` / moved-module claims.
  - Upstream boundary & CI guards: `git diff ee42ea2 -- strands_code_agent/` empty (`D-24`), legacy `pdf_to_okf`/`knowledge` guard (`gates.yml:19`) clean, `uv lock --check` (`Resolved 143 packages in 2ms`), `ruff check`, `ruff format --check` (`186` files), `xenon --max-absolute B strands_code_cli tests scripts` (exit `0`), and `lint-imports` (`77 files, 305 dependencies, 5 kept, 0 broken`).
  - Full test suites on `dbba667`: `HTTP_PROXY= HTTPS_PROXY= http_proxy= https_proxy= uv run pytest tests/ -q` (`2187 passed, 20 deselected` in `65.34s`) and `tests/rig/ tests/evals/` (`107 passed, 5 deselected`).

## Summary

total: 5
passed: 5
issues: 0
pending: 0
skipped: 0

## Gaps

none — 3 adversarial pre-check gaps surfaced and resolved mid-UAT across `95d93cf` (Test 1: activated `Entry package is composition-root-only` `import-linter` contract with explicit 11 non-entry `source_modules`, broke `loop.btw <-> loop.subagent` runtime cycle by moving `fresh_tools_for_delegate` to `policy/monty.py`) and `dbba667` (Test 3: consolidated `cost/live_pricing.py` & `loop/core.py` onto `platform_io.REGION_RE` and `APP_CONFIG_DIR_NAME`).
