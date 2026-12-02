# Requirements: Strands Code v2.1

**Defined:** 2026-11-29
**Core Value:** A single ask — spec it, build it, test it, open the PR — completes end to end without the user leaving the conversation.

---

## v2.1 Requirements

### Policy, Security & Symlink Boundaries (`Phase 24`)

- [x] **SEC-01**: Exact-file allow rules in `policy/scope.py:_rule_base_dir` (and filename-prefix globs without directory wildcards) do not promote parent directories into `effective_roots()`, closing unprompted parent-tree `read` and `write`/`edit`/`diff_gate` widening (`policy/core.py`, `policy/policy_gate.py`, `policy/diff_gate.py`) — *Verified Phase 24 (`def4ef2`)*
- [x] **SEC-02**: `policy/core.py:_is_safe_git_fetch_args` enforces a strict safe read-only flag allowlist (blocking abbreviated long options such as `--upload=`, mutating short flags `-p`/`-P`, bundled short flags `-af`/`-pf`/`-fu`, and forced `+` refspecs) while preserving plain `git fetch origin` auto-allow — *Verified Phase 24 (`def4ef2`)*
- [x] **SEC-03**: `policy/codeact.py:_unwrap_env_wrapper` unwraps glued `-S<payload>` and continues stripping `env` flags and `KEY=VALUE` assignments inside `-S` payloads so `[[deny]]` rules cannot be bypassed via `env -S` (plus horizontal backport into `policy/core.py` `shell` `[[deny]]` rules) — *Verified Phase 24 (`def4ef2`)*
- [x] **SEC-04**: Symlink-boundary parity across `platform_io.py:refuse_symlink_under_roots` (direct child of a symlinked workspace root), `dispatch/attachments.py` (absolute `@<path>` under a symlinked `cwd` or macOS `/tmp`), and `memory/memory_file.py:scan_repo` (refusing an intermediate `.agent/` symlink when reading `.agent/policy.toml`) — *Verified Phase 24 (`6eacff7`)*

### REPL Loop, Subagent, History, Cost & Session (`Phase 25`)

- [x] **LOOP-07**: Per-invocation Monty REPL cleanup in `loop/subagent.py` (safe under parallel siblings and depth-2 nested subagents), `/btw`-spawned `subagent` inheriting the `"btw"` cancel signal with deadlock-free `_close_loop_session` exit ordering, completed `/btw` turns flushing to `agent.messages` & `/cost` on main-turn error/cancel (and wiped on `/clear`), and clearing stale `btw.cancel_targets` & `both_running` on side-only cancel / post-parallel exit (`loop/pump.py`, `loop/core.py`, `policy/policy_gate.py`) — *Verified Phase 25 (`3dae586`)*
- [x] **LOOP-08**: Turn-boundary memory review `revise` (`loop/memory_review.py`) seeding from `proposal.body`, rejecting empty revise instructions, and removing resolved proposals from `CurateQueue`; failed Plan-mode turns (`loop/core.py`) not arming `mode.pending_plan = True` — *Verified Phase 25 (`3dae586`)*
- [x] **COST-03**: `cost/cost_context.py:estimate_messages_tokens` excluding raw binary `bytes` inside `toolResult["content"]`; `compact_messages` maintaining strict `user`/`assistant` alternation for Bedrock Converse; `cost/live_pricing.py` & `cost/cost_context.py` failing soft on non-numeric `fetched_at` and rejecting OpenRouter negative `"-1"` sentinel pricing — *Verified Phase 25 (`d54a566`)*
- [x] **HIST-01**: `model/history.py` converting nested `image`/`document`/`video` blocks inside `toolResult["content"]` to placeholders on media-less targets (with `canonical_prefix_hash` parity), fixing reasoning conversion edge bugs (`signature: None`, `text: None`, empty `content: []` rejected by Gemini), and `loop/btw.py` converting media blocks in forked history when routed to a media-less candidate — *Verified Phase 25 (`ed5041e`)*
- [x] **SESS-02**: `session/session_index.py` reloading and merging `index.json` under lock on mutating writes (preventing concurrent-terminal session/rename/forget clobber) and coercing non-string `updated_at` safely in `list_recent()` — *Verified Phase 25 (`d54a566`)*

### Strands Ecosystem Upgrade & Dependency Consolidation (`Phase 25.1` — Inserted)

- [x] **DEPS-01**: Lockstep upgrade to `strands-agents >=1.68.0`, `strands-harness >=0.6.0`, and `strands-agents-evals >=1.13.2`, adapting all 3 upstream breaking changes (`#6088` SDK vended subagent tool in `loop/subagent.py` & `tests/entry/test_subagent.py`, `#6509` graduated `ContextManager` / `stash -> archive`, and `#6528` default `manage_background_task` builtin tool surface + policy/subagent/Ctrl-C interaction), auditing overlap with `model/history.py` (`#6608` vendor-scoped signed reasoning) and `scripts/evals/` (`#677`/`#539`/`#689`), and re-verifying tracked upstream bridge status (`#6510`, `#6521`, `#6522`/`#6525`, `#6480`–`#6484`) — *Verified Phase 25.1 (`90b7119`, `eae4b65`)*
- [x] **DEPS-02**: Consolidate the 4 open Dependabot PR bumps (`#23` `pyyaml 6.0.4`, `#24` `pandas 3.1.1`, `#26` `import-linter 2.17`, and `#25` `openai 3.51.0` verified with `strands-agents[openai] 1.68.0`, `model/resolve.py`, and `model/discovery.py`) into `uv.lock`, and audit `pydantic-monty 0.0.23 -> 1.7.0` API compatibility against `policy/monty.py` (upgrading if clean or explicitly gating/deferring with documented rationale) — *Verified Phase 25.1 (`90b7119`, `eae4b65`)*

### Sandbox, Skills & Slash Dispatch (`Phase 26`)

- [x] **SANDBOX-03**: `sandbox/providers.py` deriving dynamic `openrouter` egress secret ref (`LITELLM_API_KEY` fallback matching peer dual-env providers), including the CLI's own venv in `[agent.filesystem].read` on cross-repo `box init`, and continuing `PATH` fallback in `_first_non_writable_tool` when a tool exists inside writable `ws/.venv/bin` — *Verified Phase 26 (`9293d76`)*
- [x] **SKILL-05**: `memory/_github.py:parse_github_spec` supporting slash-containing refs (`owner/repo@feature/foo`), `memory/skills.py:SkillIndex.remove()` removing by `entry.path.name` instead of `entry.name`, and `memory/_lock.py` advising symlink removal instead of `/skills remove` on symlinked marketplace skills — *Verified Phase 26 (`39472fa`)*
- [x] **DISP-01**: Catching `ValueError` fail-soft in bare `/skills marketplace` (`dispatch/skills_cmd.py`), `/init`, and `/memory revise` (`dispatch/memory_cmd.py`) instead of crashing `run_loop()`, plus stripping `arg` before partitioning in `/memory revise` so multi-space input parses `section` — *Verified Phase 26 (`39472fa`)*

### Routing Setup, Same-Model Effort & Provider Endpoints (`Phase 27`)

- [x] **ROUTE-04**: Live same-model routed effort application & validation — tracking `current_effort` across `loop/core.py` and `loop/routing_hook.py`, re-resolving `agent.model` via `apply_switch(..., effort=pick.effort)` when `pick.model == current_model` and `pick.effort != current_effort` without cross-model history conversion churn, mirroring in `_apply_side_pick` for `/btw`, and enabling `validate_routed_effort()` on same-model picks in `routing/core.py` — *Verified Phase 27 (`c11451d`)*
- [x] **ROUTE-05**: `/route setup` (`dispatch/route_setup.py`) populating valid default `levels` and harness-resolvable `litellm/openrouter/` IDs for OpenRouter catalog selections; `/route validate` (`routing/validate.py`, `routing/strategy.py`) rejecting missing/empty `levels`, unresolvable providers, and duplicate candidates/levels; `_openrouter_attempt` returning `None` when `OPENROUTER_API_KEY` is unset and `chain_skip_notes` guarding `and engine.decision_model` — *Verified Phase 27 (`392df7b`)*
- [x] **MODEL-10**: `litellm/` custom `base_url` explicitly passing resolved `LITELLM_API_KEY` / `OPENROUTER_API_KEY` in `client_args["api_key"]` (`model/resolve.py`, `entry/main.py`); preserving `api_mode: chat` with `OPENAI_BASE_URL` env var across launch, `/model`, `/btw`, routing, and `subagent`; `/model litellm/<id>` validating via `resolve_harness_model()` (`dispatch/model_picker.py`); `entry/first_run.py` accepting keyless `litellm/openrouter/...` with `LITELLM_BASE_URL`; `model/model_capabilities.py` rejecting falsy non-dict `match` values; `model/discovery.py` preserving non-OpenAI-named models on custom OpenAI-compatible `base_url` and honoring `ANTHROPIC_BASE_URL`/`META_BASE_URL` env fallbacks — *Verified Phase 27 (`ed377dc`, `c11451d`)*

### Declarative Capabilities & Smart Routing — vSR-Inspired (`Phases 28–29`)

- [x] **ROUTE-06**: Single declarative `reasoning_families` / capability table consolidating per-family effort levels (closing Meta effort bypass in `routing/core.py` & OpenAI family drift between `resolve.py` and `cost_context.py`), separate image vs document modality flags, streaming-tool support, and context windows across `model/model_capabilities.py`, `model/model_switch.py`, `model/resolve.py`, and `routing/core.py`
- [x] **ROUTE-07**: Zero-file-read `inspect_turn_attachments()` in `dispatch/attachments.py` + `agent.messages` token-fit check via `window_for()` deterministically pre-filtering candidates *before* `build_model_question()`, keeping `ask_text` unmodified and `prepare_turn_prompt()` post-routing as the authoritative media gate
- [x] **ROUTE-08**: SAAR prefix-cache-aware economics in `routing/core.py:gate_model()` and `routing/questions.py:route_cost_delta()` using `cache_prices_for()`, `estimate_messages_tokens(agent.messages)`, and `last_turn_monotonic` TTL decay (cache-sticky near-ties favoring `current_model`, history-aware cost deltas, optional `switch_margin` hysteresis on warm contexts; restricted-module hygiene preserved)
- [x] **ROUTE-09**: Multi-turn `user_feedback` / escalation metadata (`prev_model`, `prev_effort`, `prev_turn_failed`, `consecutive_failures`) in `routing/questions.py:build_decision_state()` fed from loop state `st`, never sending chat history, tool results, or file contents
- [x] **ROUTE-10**: Unified 1-RTT multi-question (`pick_model` + canonical `pick_effort`) routing across all 5 `DecisionModel` engines with level snapping & fallback-to-2nd-call only for non-standard candidate level sets, plus per-question uncertainty handling in `routing/transports.py:decision_result_to_engine_result` so weak/uncertain effort on `llm` still routes when `pick_model` is confident

---

## Future Requirements (`v2.2+`)

- **SKILL-04**: CLI consumes MCP servers as tools via user config (`create_harness(mcp_servers=...)`)
- **LOOP-05**: Non-interactive headless / JSON output mode for scripts and CI (any JSON/headless input loader must explicitly strip or reject caller-supplied `"toolUse"` blocks; CVE-2026-18830 / CoreBreak boundary)
- **TOOL-06**: Export trimmed session content to text file via `/copy`
- **MODE-03**: Fast/thorough effort presets layered over Plan/Act
- **REVIEW-02**: Headless / CI review runner modes

---

## Out of Scope

| Feature | Reason |
|---------|--------|
| Persistent semantic code index | Separate multi-phase project; grep-first suffices |
| Enforced token budgets | Display builds trust; halting mid-task is a separate policy decision |
| Consumer OAuth piggybacking on Gemini CLI / Code Assist | Violates Google ToS; personal Google AI Pro/Ultra plans already provide \$10–\$100/mo Developer Program credits usable via a standard AI Studio API key |
| Replacing `apply_model_action` with `strands.models.routing.ModelRouter` | `ModelRouter` pre-instantiates all candidate models, skips `convert_history()` + `RichHistory` stashes, and falls back to candidate 0 instead of holding current model |
| Replacing `BeforeToolCallEvent.cancel_tool` with `Agent.cancel()` | `Agent.cancel()` terminates the entire turn rather than redirecting at the next tool boundary |
| Honoring remote skill `allowed-tools` as permission grants | Remote `SKILL.md` frontmatter cannot bypass deny-first `PolicyClassifier` or diff gates |
| TypeScript runtime dependency (`@strands-agents/cli`) | `strands-code` remains 100% Python on `harness-py` + `strands-py` |
| Heavy external recall backends (Hindsight / OpenViking) | Rejected in `v1.0` Phase 12; Strands native markdown memory stays the backend |
| Semantic Cache (HNSW / Redis response cache, vSR) | Coding sessions mutate local files; serving cached responses to paraphrased asks is unsafe when workspace state changes |
| Envoy `ExtProc` / proxy sidecar / `HaluGate` (vSR) | Server-side multi-tenant infra; out of scope for a `uv`-installed local CLI with `PolicyGateHandler`, `DiffGate`, credential scrubbing, and `ToolUseGuard` |
| Keyword or prompt-length heuristics for model selection (vSR) | Preserves `docs/ROUTING.md` invariant ("short asks can still mean deep work"); deterministic filters apply strictly to hard capability/context limits |

---

## Traceability

| Requirement | Phase | Status |
|-------------|-------|--------|
| SEC-01 | Phase 24 | Complete |
| SEC-02 | Phase 24 | Complete |
| SEC-03 | Phase 24 | Complete |
| SEC-04 | Phase 24 | Complete |
| LOOP-07 | Phase 25 | Complete |
| LOOP-08 | Phase 25 | Complete |
| COST-03 | Phase 25 | Complete |
| HIST-01 | Phase 25 | Complete |
| SESS-02 | Phase 25 | Complete |
| DEPS-01 | Phase 25.1 | Complete |
| DEPS-02 | Phase 25.1 | Complete |
| SANDBOX-03 | Phase 26 | Complete (Phase 26) |
| SKILL-05 | Phase 26 | Complete (Phase 26) |
| DISP-01 | Phase 26 | Complete (Phase 26) |
| ROUTE-04 | Phase 27 | Complete (Phase 27) |
| ROUTE-05 | Phase 27 | Complete (Phase 27) |
| MODEL-10 | Phase 27 | Complete (Phase 27) |
| ROUTE-06 | Phase 28 | Complete (`28-VERIFICATION.md` PASSED) |
| ROUTE-07 | Phase 28 | Complete (`28-VERIFICATION.md` PASSED) |
| ROUTE-08 | Phase 29 | Complete (`29-VERIFICATION.md` PASSED) |
| ROUTE-09 | Phase 29 | Complete (`29-VERIFICATION.md` PASSED) |
| ROUTE-10 | Phase 29 | Complete (`29-VERIFICATION.md` PASSED) |

**Coverage:**
- `v2.1` requirements: 22 total
- Mapped to phases: 22
- Unmapped: 0 ✓
