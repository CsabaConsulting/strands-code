---
created: 2026-11-29T17:04:00-08:00
title: Fix sandbox box-init, skills, and slash-dispatch bugs (8 findings)
area: sandbox
priority: high
source: full-codebase-audit (2026-11-29)
files:
  - strands_code_cli/sandbox/providers.py
  - strands_code_cli/dispatch/skills_cmd.py
  - strands_code_cli/dispatch/memory_cmd.py
  - strands_code_cli/loop/core.py
  - strands_code_cli/memory/_github.py
  - strands_code_cli/memory/skills.py
  - strands_code_cli/memory/_lock.py
---

## Overview

Eight sandbox `box init`, skills marketplace/registry, and slash-dispatch error-handling bugs discovered during the full `strands_code_cli/` audit (2 HIGH, 4 MEDIUM, 2 LOW).

---

### 1. [HIGH] `init_box_config` detects `openrouter` from `LITELLM_API_KEY` but hardcodes `secret.ref = "env://OPENROUTER_API_KEY"`

- **Locations:**
  - `strands_code_cli/sandbox/providers.py:194` (`_providers_from_env`)
  - `strands_code_cli/sandbox/providers.py:579-586` (`_STATIC_EGRESS_SPECS["openrouter"]`)
  - `strands_code_cli/sandbox/providers.py:693-699` (`_provider_egress_entries`)
- **Trigger / Repro:** Set `LITELLM_API_KEY=sk-...` (without `OPENROUTER_API_KEY`) and run `strands-code box init`. Live repro: `init_box_config(..., env={"LITELLM_API_KEY": "sk-litellm-test", "PATH": "/usr/bin:/bin"})` emits `providers=("openrouter",)` and `[egress.openrouter.secret] ref = "env://OPENROUTER_API_KEY"`.
- **Actual vs Expected:** Unlike peer dual-env providers (`_google_egress_spec` -> `GEMINI_API_KEY`, `_meta_egress_spec` -> `META_API_KEY`, `_github_egress_specs` -> `GH_TOKEN`), `openrouter` lives in `_STATIC_EGRESS_SPECS` and ignores `LITELLM_API_KEY`, breaking Strands Box runtime credential injection.

---

### 2. [HIGH] Cross-repo `strands-code box init` omits the CLI's own virtualenv from `[agent.filesystem].read` when the target repo has `.venv`

- **Locations:**
  - `strands_code_cli/sandbox/providers.py:415-420` (`_resolve_venv_dir`)
  - `strands_code_cli/sandbox/providers.py:503-537` (`resolve_runtime_paths`)
- **Trigger / Repro:** Install `strands-code` in a standalone venv (e.g., `uv tool install strands-code` or a tools `.venv`) and run `strands-code box init` inside another repo that has its own `.venv/`.
- **Actual vs Expected:** `_resolve_venv_dir` prefers `ws / ".venv"` and drops `py_bin.parent.parent` (the CLI's own venv). Generated `box.toml` runs `<cli_venv>/bin/strands-code` without adding `<cli_venv>` to `[agent.filesystem].read`, so `strands-code box run` fails immediately on startup (`pyvenv.cfg` / site-packages unreadable). Include the CLI's own venv alongside the workspace `.venv`.

---

### 3. [MEDIUM] `_first_non_writable_tool` aborts `PATH` fallback when a tool exists inside writable `ws/.venv/bin`

- **Locations:** `strands_code_cli/sandbox/providers.py:313-330`
- **Trigger / Repro:** Repo contains `ws/.venv/bin/ruff` (or `pytest`) AND a non-writable `ruff` (or `pytest`) is installed on `PATH` (e.g. `/usr/local/bin/ruff`, `~/.local/bin/ruff`).
- **Actual vs Expected:** Lines 321-322 immediately `return _usable_non_writable_candidate(cand, write_paths)` (returns `None` because `ws` is writable) instead of `hit = ...; if hit is not None: return hit` and continuing the `env_path` loop. Valid non-writable `[tool.ruff]` / `[tool.pytest]` entries are omitted from `box.toml`.

---

### 4. [MEDIUM] Uncaught `ValueError` in bare `/skills marketplace`, `/init`, and `/memory revise` crashes the REPL session

- **Locations:**
  - `strands_code_cli/dispatch/skills_cmd.py:243-253` (`_skills_marketplace_cmd` calls `_marketplace_list_reply()` on L245 *outside* `try/except ValueError` on L250-253; `load_marketplaces()` in `memory/_catalog.py:121-134` raises `ValueError` on malformed YAML or symlinked `marketplaces.yaml`)
  - `strands_code_cli/dispatch/memory_cmd.py:214` (`read_memory_section`), `:230` (`load_memory`)
  - `strands_code_cli/loop/core.py:543` (`_dispatch_turn_input` does not catch `ValueError`)
- **Trigger / Repro:** Run bare `/skills marketplace` with corrupt/symlinked `marketplaces.yaml`, or `/init` / `/memory revise Build <instr>` with symlinked `STRANDS.md` / `.agent/MEMORY.md`.
- **Actual vs Expected:** Uncaught `ValueError` terminates `run_loop()`. Catch `ValueError` and return a sanitized `"reply"` error (matching `/skills marketplace list`, `/policy`, and `/route`).

---

### 5. [MEDIUM] `parse_github_spec` rejects slash-containing git refs (`owner/repo@feature/foo`)

- **Locations:** `strands_code_cli/memory/_github.py:140-154` (`parse_github_spec`) vs `:98-108, 218` (`_validate_git_ref`, `resolve_github_commit`)
- **Trigger / Repro:** Run `/skills install owner/repo@feature/foo` or `/skills marketplace add https://github.com/owner/repo@release/v1.0`.
- **Actual vs Expected:** Line 148 splits `rel` on `"/"` *before* partitioning off `@ref`, so branches/tags containing `/` yield `len(parts) > 2` and raise `ValueError: Expected owner/repo[@ref]` even though `_validate_git_ref` and `resolve_github_commit` explicitly support `/`.

---

### 6. [MEDIUM] `SkillIndex.remove()` deletes by `entry.name` instead of `entry.path`, failing (or targeting the wrong folder) on mismatched local skill directories

- **Locations:** `strands_code_cli/memory/skills.py:146-163` (`_load_local_entries`), `:289-291` (`SkillIndex.remove`), `:305-328` (`remove_skill`)
- **Trigger / Repro:** Create `.agent/skills/my_custom_folder/SKILL.md` with frontmatter `name: greet-me` (loaded with `strict=False`), then run `/skills remove greet-me`.
- **Actual vs Expected:** `remove()` calls `remove_skill(self.skills_dir, entry.name)`, looking for `.agent/skills/greet-me` -> returns `False` (`my_custom_folder` stays) or deletes an unrelated `greet-me/` folder if present. Derive directory name from `entry.path.name` when under `self.skills_dir`.

---

### 7. [LOW] `/memory revise` rejects input with multiple spaces after `revise`

- **Locations:** `strands_code_cli/dispatch/memory_cmd.py:209-213` (`_revise_action`)
- **Trigger / Repro:** Run `/memory revise  Build  keep it short` (2+ spaces after `revise`).
- **Actual vs Expected:** `_verb, _, arg = rest.partition(" ")` leaves leading spaces on `arg`, so `arg.partition(" ")` yields `section = ""` and prints `_MEMORY_USAGE`. Strip `arg` before partitioning.

---

### 8. [LOW] Symlinked marketplace skill drift warning tells the user to run `/skills remove <key>`, which refuses symlinks

- **Locations:** `strands_code_cli/memory/_lock.py:273-277` (`_verify_single_skill_dir`) vs `:232-233` (`remove_installed_skill`), `strands_code_cli/dispatch/skills_cmd.py:432-433`
- **Trigger / Repro:** Place a symlink at `.agent/skills-marketplaces/<ns>/<skill>` and run `/skills` -> warning says `"run '/skills remove <ns>:<skill>'."`; running that command returns `"Refused to remove symlinked skill..."`.
- **Actual vs Expected:** Align warning text with `_lock.py:312` (`"remove symlink to recover"`) instead of advising a command that intentionally refuses symlinks.

---

## Verification Plan

- Add unit regression tests in `tests/sandbox/`, `tests/dispatch/`, and `tests/memory/` covering each fix.
- Run `uv run pytest tests/sandbox/ tests/dispatch/ tests/memory/` plus `ruff`, `xenon`, and `lint-imports`.
