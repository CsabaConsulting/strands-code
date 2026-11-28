---
last_mapped_commit: fcf62da
last_mapped_at: 2026-11-28
---
# Coding Conventions

**Analysis Date:** 2026-11-28

## Naming & Module Layout

- `snake_case.py` for all modules across `strands_code_agent/`, `strands_code_cli/`, `tests/`, and `scripts/`.
- Test files mirror the subpackage under `tests/` (`tests/agent/`, `tests/cost/`, `tests/dispatch/`, `tests/entry/`, `tests/evals/`, `tests/loop/`, `tests/memory/`, `tests/model/`, `tests/policy/`, `tests/rig/`, `tests/routing/`, `tests/sandbox/`, `tests/session/`, `tests/ui/`).
- Public functions/methods use `snake_case`; private helpers/methods use a single leading underscore (`_parse_frontmatter`, `_atomic_swap_skill_dir`); module-level constants use `UPPER_SNAKE_CASE`; classes use `PascalCase`.
- Zero facade/re-export barrel bloat inside `strands_code_cli/`: `strands_code_cli/__init__.py` exposes only a lazy `main` attribute (via `__getattr__`) and calls `disable_cwd_dotenv()` on import. Import directly from canonical submodules (with the single documented exception `sandbox/monty.py` downward alias to `policy/monty.py` preserved for external callers).

## Style, Lint & Complexity Gates

- **Ruff (`[tool.ruff]` in `pyproject.toml`):** `target-version = "py311"`, `force-exclude = true`, `select = ["E", "F", "I"]`, `ignore = ["E501"]`. Run `uv run ruff check strands_code_cli tests scripts` and `uv run ruff format --check strands_code_cli tests scripts`. `strands_code_agent/` is excluded to preserve upstream parity (`D-24`).
- **Cyclomatic Complexity (`xenon` / `radon`):** Every function, method, and class average across `strands_code_cli/`, `tests/`, and `scripts/` must satisfy `xenon --max-absolute B` (`CC <= 10`).
- **Architecture Contracts (`[tool.importlinter]`):** Enforced via `uv run --group dev lint-imports` (`5 kept, 0 broken`). Never introduce upward, cross-leaf, or cycle imports across layers or bypass `entry/` as composition root.

## Shared DRY Leaves (Mandatory Reuse)

- **File persistence & symlink safety (`strands_code_cli/platform_io.py`):** Always use `atomic_write_text()`, `ensure_private_dir()`, `refuse_symlink()`, and `refuse_symlink_under_roots()` (`mkstemp` + `0o600` private / `0o664 & ~umask` repo files + `0o700` dir + `os.replace`). Never write hand-rolled `write_text()` or temp-rename logic for config, cache, policy, session, or marketplace state.
- **Unsafe / control / surrogate char validation (`strands_code_cli/platform_io.py`):** Use `has_unsafe_chars()` everywhere (model IDs, URLs, display labels, skill names, eval models) — do not write parallel inline `unicodedata.category` loops.
- **Strict JSON parsing & env helpers (`strands_code_cli/platform_io.py`):** Reuse `reject_json_constant` (`parse_constant=`), `nonempty_env()`, `is_in_strands_box()`, `APP_CONFIG_DIR_NAME`, `TRUTHY`, `REGION_RE`.
- **Provider normalization (`strands_code_cli/model/provider_id.py`):** Reuse `provider_of()` (and `vendor_of()`) rather than ad-hoc prefix parsing across packages.
- **Terminal & inline prompt safety (`strands_code_cli/ui/console.py`, `strands_code_cli/ui/output.py`):** Render dynamic/untrusted text via `print_plain()` / `print_rendered()`, sanitize via `sanitize_display()` / `sanitize_multiline()`, and prompt interactively via `ui.output.prompt_inline()`.

## Restricted-Module Hygiene

- Enforced automatically by `tests/cost/test_cost_context.py`:
  - Zero `os.environ` / `os.getenv` tokens in `entry/main.py`, `cost/cost_context.py`, `model/{model_switch,history,discovery,resolve}.py`, `dispatch/{core,route_setup,model_picker,skills_cmd,memory_cmd,session_cmd}.py`, and `loop/{core,history,routing_hook,memory_review,metrics,pump}.py`.
  - Zero unnegated `"budget"`, `"enforce"`, `"quota"`, or `"halt"` substrings in those restricted `model/`, `cost/`, `dispatch/`, and `loop/` modules plus `strands_code_agent/utils.py`.

## Upstream Boundary (`D-24`)

- Keep `strands_code_agent/` byte-pristine relative to upstream (`git diff ee42ea2 -- strands_code_agent/` empty). Place all CLI functionality and retireable upstream bridges inside `strands_code_cli/`.

---
*Conventions resynced for v2.0 Phase 23: 2026-11-28*
