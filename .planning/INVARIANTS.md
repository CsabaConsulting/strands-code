# Cross-Cutting Invariants & Discussion Hygiene

> Mandatory guardrails for `/gsd-discuss-phase`, `/gsd-plan-phase`, and implementation PRs.
> Created 2026-11-25 after auditing Phases 13–19 to prevent accidental cross-phase drift, Row-1 anchoring, and unverified constraints.

---

## 1. Discussion-Phase Hygiene Rules (`/gsd-discuss-phase` & `/gsd-plan-phase`)

1. **Peer Parity Matrix first:** Before asking design questions on any recurring cross-cutting axis (model providers, routing engines, protected/sensitive paths, config persistence, `/cost` lanes, env vars, CLI surface), present a single compact table showing how every existing peer behaves today.
2. **One atomic decision per question:** Never bundle two independent axes into a single option row (for example, coupling two separate opt-in flags, or bundling policy-protection scope with live integration test scope). Split independent decisions into separate questions.
3. **"Match Existing Pattern" default burden of proof:** Consistency across peers is the default baseline. Any option proposing an exception (e.g., opt-in flag vs auto-detection, config-only vs `/route setup`, `actual` vs `estimated` spend, fail-soft vs fail-loud) MUST name the specific technical or security threat that justifies diverging and carry a `⚠️ Breaks parity with Phase X` note.
4. **Verify constraint claims before locking:** Every complexity, upstream, or policy-engine justification (e.g., `xenon CC <= 10`, Strands Harness behavior, Dogwood default-deny interaction) must be verified with concrete `file:line` references and live metrics (`uv run radon cc`) before presenting options.
5. **No unilateral shifts in "Pre-decided anchors":** Do not bury cross-phase overrides, parity breaks, or new architectural choices inside an italicized "not re-asked" preamble. Surface them explicitly as questions or parity table rows.

---

## 2. Horizontal Backport Rule & Single-Source DRY Helpers

Whenever a phase hardens or fixes a shared pattern — such as:
- network timeouts / retry caps in catalog discovery,
- symlink-refused atomic `0o600` file writes (`platform_io.atomic_write_text` / `refuse_symlink`),
- credential scrubbing regexes (`cost/cost_context.py:scrub_credentials`),
- control-char / surrogate / unsafe-char checks (`platform_io.has_unsafe_chars` — never add parallel inline `unicodedata.category` loops),
- provider normalization (`model/provider_id.py:provider_of`), interactive inline prompts (`ui/output.py:prompt_inline`), or
- protected-path policy downgrades (`policy/core.py`) —

sweep **all existing peer functions** across `strands_code_cli/` in the same phase/commit rather than hardening only the newest addition, and import the shared leaf instead of duplicating helpers.

---

## 3. Cross-Cutting Checklists

### A. Adding or Updating a Model Provider

| Layer / File | What to Check / Update |
|---|---|
| `pyproject.toml` | `[project.optional-dependencies]` extra matching `strands-agents[<extra>]` |
| `strands_code_cli/dispatch/model_picker.py` | `_SDK_EXTRA_HINTS` mapping provider prefix to extra name |
| `strands_code_cli/entry/first_run.py` | `_KNOWN_EXPLICIT_PROVIDERS`, `_PROVIDER_ENV_KEYS`, `_AMBIENT_DEFAULT_MODELS`, `_LITELLM_ANY_KEYS`, `_check_explicit_provider`, scoped `*_BASE_URL` / provider env validation (never leaking to other providers!) |
| `strands_code_cli/model/provider_id.py` & `strands_code_cli/model/provider_config.py` | `provider_of()`, `save_model_choice()` clearing `base_url`/`api_mode` across providers, `_validate_base_url` (reusing `platform_io.has_unsafe_chars`) |
| `strands_code_cli/model/credentials.py` & `strands_code_cli/entry/main.py` | Credential helpers, `model_for_config()`, `_build_web_fetch_model()`, `build_agent()` `base_url`/`api_mode` wiring |
| `strands_code_cli/model/{model_switch,history,discovery,resolve}.py` | `supports_reasoning()`, `_MEDIA_LESS`, `_NO_STREAMING_TOOLS`, `convert_history()` / `prepare_resumed_history()`, `_discover_*_models()` (with `timeout`/`max_retries` caps & `has_unsafe_chars`), `_vendor_of()`, `_vendor_family()`, `configure_*_for_model()`, `resolve_harness_model()` |
| `strands_code_cli/cost/live_pricing.py` | `_litellm_keys()`, `platformdirs.user_cache_dir("strands-code")` cache helpers |
| `strands_code_cli/cost/cost_context.py` | `MODEL_PRICING`, `MODEL_LIMITS`, `window_for()`, `_default_cache_rates()`, `_CRED_PATTERNS` (`scrub_credentials`) |
| `strands_code_cli/sandbox/providers.py` | `CORE_PROVIDERS`, `_provider_from_model_id()`, `_providers_from_env()`, `_egress_specs_for_providers()`, `_collect_box_warnings()` |
| `tests/conftest.py` | Add ALL provider API key / endpoint / region env vars to `_PROVIDER_ENV_VARS` |

### B. Adding or Updating a Routing Engine

| Layer / File | What to Check / Update |
|---|---|
| `strands_code_cli/routing/transports.py` | `DecisionModel` subclass, `read_env_api_key()`, `valid_base_url()`, `valid_model_id()`, 64 KiB body fit, explicit `Uncertain` handling |
| `strands_code_cli/routing/{strategy,validate,core}.py` | `_VALID_ORDER_ENGINES`, `_VALID_PRIMARY_ENGINES`, `_ENGINE_KEYS`, `*_engine_ready()`, `chain_skip_notes()`, `/route validate` checks |
| `strands_code_cli/dispatch/route_setup.py` | `_ENGINE_LABELS`, `_setup_engine_order()`, `_setup_gather_engine_models()`, `_route_validate_message()` |
| `strands_code_cli/cost/cost_context.py` | `/cost` routing row lane (`actual` vs `estimated` vs unknown) & provenance |
| `strands_code_cli/sandbox/providers.py` | `_providers_from_routing()`, `_providers_from_env()`, egress spec & `policy.dw` rules |
| `tests/conftest.py` | Add engine API key & host env vars to `_PROVIDER_ENV_VARS` |

### C. Adding or Updating Protected / Sensitive Paths

| Layer / File | What to Check / Update |
|---|---|
| `strands_code_cli/policy/core.py` | `_is_protected_skills_or_config_path()` (`protected_dirs` & `protected_files` covering repo `.agent/*` configs/skills/memory, `STRANDS.md`, `~/.config/strands-code`, `~/.cache/strands-code`, `~/.config/strands-box`, `~/.local/share/strands-box`) |
| `strands_code_cli/policy/policy_gate.py` | Disable `"Always — approve + remember rule"` on protected paths so dead `[[allow]]` rules are never written |
| `strands_code_cli/dispatch/attachments.py` & `strands_code_cli/policy/monty.py` | Keep `@file`/`/file` attachment resolution and Monty `codeact_read`/`write`/`edit`/`shell` aligned with protected & sensitive floors |
| `strands_code_cli/sandbox/{box,render}.py` | Keep Strands Box host config outside `[agent.filesystem].write` and verify consistency with `policy.dw` |

### D. Persisted Config & Cache Files

- Resolve directories via `platformdirs.user_config_dir` / `user_data_dir` / `user_cache_dir` (never hardcode `Path.home() / ".cache"`).
- Refuse symlinks on **both** target file and parent directory (`platform_io.refuse_symlink` / `refuse_symlink_under_roots`).
- Write via `platform_io.atomic_write_text` (`tempfile.mkstemp(..., dir=path.parent)`, `0o600` private / `0o664 & ~umask` repo files, `0o700` dir, `os.replace`, unlink temp on error).

---

## 4. Static Repo Invariants & Architecture Contracts (CI-Enforced)

- `strands_code_agent/` remains unmodified on `main` (`git diff ee42ea2 -- strands_code_agent/` empty) so upstream resyncs stay conflict-free; put CLI code and temporary upstream-PR workarounds in `strands_code_cli/` as isolated, auto-retiring bridges, editing `strands_code_agent/` only on a dedicated upstream-PR branch or with explicit user approval when wrapping from `strands_code_cli/` is impossible.
- **Upstream-first contribution & bridge retirement:** For generic bugs or gaps in upstream repos (`aws-samples/sample-strands-code-agent`, `strands-agents/harness-sdk`, `strands-agents/sdk-python`, `strands-agents/box`, or other AWS dependencies), detour to file an upstream issue (and PR when applicable), tag any interim `strands_code_cli/` bridge with `# Upstream: <org>/<repo>#<id> — retire once released`, and track it in `docs/upstream/` + `.planning/STATE.md` for clean removal on future upstream resyncs.
- **Strict 7-layer DAG & 5 `import-linter` contracts (`[tool.importlinter]` in `pyproject.toml`):**
  1. `Strict 7-layer DAG hierarchy`: `entry -> loop -> dispatch -> sandbox -> routing -> model | policy | memory -> cost | session | ui -> platform_io`
  2. `Entry package is composition-root-only` (only `strands_code_cli -> strands_code_cli.entry.main` allowed)
  3. `Pure leaves are independent of each other` (`cost`, `session`, `ui`)
  4. `Feature packages never import loop` (`dispatch`, `sandbox`, `routing`, `model`, `policy`, `memory`)
  5. `loop.pump never imports loop.core`
- Zero `os.environ` / `os.getenv` tokens across restricted modules (`entry/main.py`, `cost/cost_context.py`, `model/{model_switch,history,discovery,resolve}.py`, `dispatch/{core,route_setup,model_picker,skills_cmd,memory_cmd,session_cmd}.py`, `loop/{core,history,routing_hook,memory_review,metrics,pump}.py`).
- Zero unnegated `"budget"`, `"enforce"`, `"quota"`, or `"halt"` substrings in those restricted `model/`, `cost/`, `dispatch/`, and `loop/` modules plus `strands_code_agent/utils.py`.
- `xenon --max-absolute B strands_code_cli tests scripts` (`CC <= 10`) and `lint-imports` (`5 kept, 0 broken`) pass in CI (`.github/workflows/gates.yml`).

---

## 5. Mandatory UAT Adversarial Pre-Check Protocol (`/gsd-verify-work`)

Never ask the user to `pass` or `fail` a UAT test straight from a happy-path probe. Before presenting each UAT item in `/gsd-verify-work`, execute this adversarial loop on `HEAD` and surface its findings first.

### A. 5-Angle Adversarial Verification Checklist

| Angle | What to Attack / Verify | Common False-Pass Trap to Reject |
|---|---|---|
| **1. Probe Realism & Non-Mocked Seams** | Inspect mocks, fixtures, temp roots, TTY vs non-TTY paths, and real SDK objects (`model_id_of()`, `AnthropicModel`/`OpenAIResponsesModel`/`GeminiModel`, `Agent`). | Mock objects returning synthetic IDs (`"openai/gpt-5"` instead of bare `"gpt-5"`), `/tmp` allowed-root masking symlink escapes, or model instruction compliance masking unexecuted gates. |
| **2. Adversarial / Bypass / Boundary Inputs** | Test `sh -c` quote inversion, non-BMP Unicode/TOML surrogates, `~` expansion, relative vs absolute globs, `curl`/`tool` exfil & write flags (`file://`, `$VAR`, `-H @file`), intermediate/ancestor symlinks, corrupt/symlinked repo configs vs home defaults, ANSI/OSC escapes, tar decompression/JSON bounds, and unhandled exceptions (`EOFError`, `StopIteration`, closed-loop retries). | Testing ASCII-only strings, leaf-only `.is_symlink()`, happy `200 OK` without retry, or checking clean repo TOML without corrupt repo overriding home `[[deny]]`. |
| **3. Sibling-Tool & Peer-Parity Symmetry** | Sweep all sibling tools (`read`/`search`/`write`/`edit`/`shell`/`python_repl`/`subagent`/`skills`), sibling subcommands (`install`/`update`/`sync`/`remove`, `box init`/`doctor`/`run`), and all call sites (`main`, `/model`, `/route`, `/btw`, `subagent`, `--session-id` resume). | Fixing/probing `read` while missing `search` (`file_glob`/bare fallback) or fixing `sync` while missing `update`, or fixing `write`/`edit` `.env*` while missing `~/.ssh/` & `~/.aws/`. |
| **4. Cross-Phase Drift & Multi-Hop Interaction** | Run post-switch turns (never stop at a `/model` banner), multi-hop away-tail restores (`A -> B -> C -> A`), and verify later phases (e.g., Phase 19.1 `/btw`, `subagent`, `PolicyGateHandler`) didn't break earlier UAT guarantees. | Asserting switch message text without sending a follow-up turn, or running switch-back with 0 away-model turns. |
| **5. Pre-Pass Disclosure & Artifact Sync** | Tighten and re-run probes for any probe blind spot; surface any real code/security gap with exact `file:line` + live repro before asking for sign-off. | Silently passing known blind spots or omitting unverified gaps from `{phase}-UAT.md` evidence. |

### B. Mandatory Pre-Pass Response Template

Every UAT prompt presented to the user MUST contain this block right above the `pass` / issue prompt:

```markdown
### Adversarial Pre-Check (Pre-Pass Loop)
- **Gaps found:** *(list each `[Code/Security Gap]` or `[Probe Blind Spot]` with exact `file:line` + live repro; write `None` only after running checks across Angles 1–4)*
- **Cleared checks:** *(1-line summary of the concrete adversarial/boundary checks executed on `HEAD` that passed)*
```

### C. UAT Artifact Rule (`{phase}-UAT.md`)
- Every passed or pending entry's `evidence:` in `{phase}-UAT.md` MUST record both the functional probe result and the adversarial pre-check findings/clearances on `HEAD`.
- If the loop uncovers a **probe blind spot**, tighten and re-run the probe before asking for `pass`.
- If the loop uncovers a **real code or security gap**, present the `file:line` + live repro upfront and let the user choose whether to fix now or record it in `## Gaps` before signing off.
