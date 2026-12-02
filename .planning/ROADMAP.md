# Roadmaps & Milestones

## Completed Milestones

- ✅ **v1.0 Conversational Coding CLI** — Phases 1–12 (shipped 2026-10-16) — [Archive](milestones/v1.0-ROADMAP.md)
- ✅ **v2.0 Ecosystem Alignment, Marketplaces, Sandbox & Evals** — Phases 13–23 (shipped 2026-11-28) — [Archive](milestones/v2.0-ROADMAP.md)

---

# Roadmap: Strands Code (`v2.1` — Stabilization & Smart Routing)

## Overview (`v2.1`)

`v2.1` resolves all **41** verified bugs surfaced by the post-`v2.0` full-codebase audit (`strands_code_cli/`) and delivers **5** `vllm-project/semantic-router`-inspired routing & effort upgrades across **7 phases (Phases 24–29, including inserted Phase 25.1)** and **22 requirements**. Each phase enforces inline hygiene (`ruff check`, `ruff format --check`, `xenon --max-absolute B`, `lint-imports` 5/5, `tests/cost/test_cost_context.py` restricted-module checks, user-doc updates where behavior changes, and archiving resolved todos to `.planning/todos/done/`).

## Phases

- [x] **Phase 24: Policy, Security & Symlink-Boundary Hardening** — Close all 3 HIGH policy/RCE/deny bypasses and fix symlink-boundary false refusals/leaks (`SEC-01`..`SEC-04`, 6 bugs, completed 2026-11-29)
- [x] **Phase 25: REPL Loop, Subagent, History, Cost & Session Stabilization** — Fix concurrency/deadlock bugs, media token inflation, Bedrock compaction alternation, history conversion, and multi-terminal session persistence (`LOOP-07`, `LOOP-08`, `COST-03`, `HIST-01`, `SESS-02`, 16 bugs, completed 2026-11-30)
- [x] **Phase 25.1: Strands Ecosystem Upgrade & Dependency Consolidation** *(INSERTED)* — Lockstep upgrade to `strands-agents >=1.68.0`, `strands-harness >=0.6.0`, and `strands-agents-evals >=1.13.2` (adapting `#6088`, `#6509`, `#6528`), consolidate Dependabot PRs `#23`–`#26` (`pyyaml`, `pandas`, `openai 3.x`, `import-linter`), and keep `pydantic-monty==0.0.23` via harness pin (`DEPS-01`, `DEPS-02`, completed 2026-11-30)
- [x] **Phase 26: Sandbox `box init`, Skills & Slash-Dispatch Hardening** — Fix Strands Box credential/venv generation, skill ref/removal mismatches, and uncaught REPL `ValueError`s (`SANDBOX-03`, `SKILL-05`, `DISP-01`, 8 bugs, completed 2026-12-01)
- [ ] **Phase 27: Routing Setup, Same-Model Effort & Provider Endpoint Fixes** — Make `/route setup` work out of the box, apply same-model routed effort live, and align custom `base_url`/`api_mode`/discovery across providers (`ROUTE-04`, `ROUTE-05`, `MODEL-10`, 11 bugs)
- [ ] **Phase 28: Declarative Capabilities & Hard Pre-Filtering (vSR #5 & #1)** — Unify per-family capability metadata and deterministically pre-filter routing candidates by attachment modality and context fit (`ROUTE-06`, `ROUTE-07`, 2 enhancements)
- [ ] **Phase 29: Smart Routing Economics, Escalation & 1-RTT Decisions (vSR #2, #3, #4)** — Add cache-sticky SAAR economics, privacy-safe multi-turn escalation metadata, and 1-RTT joint model+effort routing (`ROUTE-08`, `ROUTE-09`, `ROUTE-10`, 3 enhancements)

---

## Phase Details

### Phase 24: Policy, Security & Symlink-Boundary Hardening

**Goal**: Eliminate the 3 HIGH policy/shell/RCE bypasses and fix 3 symlink-boundary false refusals/leaks without breaking any existing policy or attachment contracts.
**Depends on**: Milestone `v2.0`
**Requirements**: `SEC-01`, `SEC-02`, `SEC-03`, `SEC-04`
**Source Todos**: [.planning/todos/done/2026-11-29-fix-policy-security-bugs.md](todos/done/2026-11-29-fix-policy-security-bugs.md) (6 bugs: 3 HIGH, 2 MEDIUM, 1 LOW — resolved)
**Success Criteria** (what must be TRUE):
  1. Allowing a single file via `read("~/notes.txt")` (`_rule_base_dir`) never unlocks unrelated files or subdirectories under `Path.home()`, and single-file `write`/`edit` allow rules do not widen `diff_gate` or `_decide_file_tool` confinement to sibling paths.
  2. `is_fetch_get` uses a strict read-only `git fetch` allowlist rejecting abbreviated `--upload=` prefixes, mutating short flags (`-p`, `-P`), bundled short flags (`-af`, `-pf`, `-fu`), and forced `+` refspecs while keeping `git fetch origin` auto-allowed.
  3. `codeact_shell` `[[deny]]` candidate unwrapping handles glued `env -S<payload>` and continues stripping `env` flags and `KEY=VALUE` assignments after splitting `-S`.
  4. `refuse_symlink_under_roots`, `@<path>` attachment traversal under a symlinked `cwd`/macOS `/tmp`, and `scan_repo()` reading `.agent/policy.toml` handle workspace root vs intermediate symlinks consistently and pass all new + existing tests cleanly under `ruff`, `xenon`, and `lint-imports`.

**Plans**: 2 plans

Plans:
**Wave 1**

- [x] `24-01-PLAN.md` — Tracer: policy exact-file scope (`SEC-01`), strict `git fetch` allowlist (`SEC-02`), and `env -S` + shell `[[deny]]` unwrapping (`SEC-03`) (`def4ef2`)

**Wave 2** *(blocked on Wave 1 completion)*

- [x] `24-02-PLAN.md` — Symlink-boundary symmetry across `platform_io`, `attachments`, and `scan_repo` (`SEC-04`), inline hygiene gates & todo archival (`6eacff7`)

---

### Phase 25: REPL Loop, Subagent, History, Cost & Session Stabilization

**Goal**: Eliminate REPL concurrency/deadlock/loss bugs, fix media `bytes` token inflation & Bedrock compaction alternation, repair nested/forked history conversion, and make `SessionIndex` concurrency-safe.
**Depends on**: Phase 24
**Requirements**: `LOOP-07`, `LOOP-08`, `COST-03`, `HIST-01`, `SESS-02`
**Source Todos**: [.planning/todos/done/2026-11-29-fix-loop-history-and-cost-bugs.md](todos/done/2026-11-29-fix-loop-history-and-cost-bugs.md) (16 bugs: 7 HIGH, 8 MEDIUM, 1 LOW — resolved)
**Success Criteria** (what must be TRUE):
  1. Parallel sibling and depth-2 nested subagents keep isolated Monty REPL lifetimes (`_wrap_subagent_cleanup` never tears down still-running siblings/parents); `/btw`-spawned `subagent` approvals abort cleanly on side-only Ctrl-C and session exit never deadlocks `side_pool`; completed `/btw` turns flush on main-turn error/cancel and wipe on `/clear`; stale `btw.cancel_targets` and `both_running` reset properly.
  2. Turn-boundary memory `revise` seeds from `proposal.body` and removes accepted proposals from `CurateQueue`; failed Plan-mode turns leave `mode.pending_plan = False`.
  3. `estimate_messages_tokens()` ignores raw binary `bytes` inside `toolResult["content"]`, `compact_messages()` never produces consecutive `role: "user"` messages or dangling idle user turns for Bedrock Converse, and `live_pricing` / `cost_context` fail soft on non-numeric `fetched_at` and ignore negative `"-1"` sentinel prices.
  4. `convert_history()` converts nested `image`/`document`/`video` blocks inside `toolResult["content"]` and `fork_btw_history()` converts media blocks when switching/routing to media-less targets; reasoning edge cases (`signature: None`, `text: None`, empty `content: []`) are handled cleanly; `SessionIndex` reloads & merges under lock on mutating writes and tolerates corrupt `updated_at` in `list_recent()`.

**Plans**: 3 plans

Plans:
**Wave 1**

- [x] `25-01-PLAN.md` — Tracer: binary-safe `estimate_messages_tokens`, Bedrock-safe `compact_messages`, fail-soft pricing caches, and `fcntl.flock` `SessionIndex` (`COST-03`, `SESS-02`) (`d54a566`)
- [x] `25-02-PLAN.md` — Tracer: nested `toolResult` media conversion & `canonical_prefix_hash` parity, reasoning edge fixes, alternation merge, and `/btw` fork media stripping (`HIST-01`) (`ed5041e`)

**Wave 2** *(blocked on Wave 1 completion)*

- [x] `25-03-PLAN.md` — Tracer: per-invocation subagent Monty cleanup, `/btw` subagent cancel & exit ordering, `btw.pending` flush/wipe, boundary memory `revise` + Plan failure guard, and full gate verification (`LOOP-07`, `LOOP-08`) (`3dae586`)

---

### Phase 25.1: Strands Ecosystem Upgrade & Dependency Consolidation

**Goal**: Upgrade the Strands Python ecosystem (`strands-agents >=1.68.0`, `strands-harness >=0.6.0`, `strands-agents-evals >=1.13.2`) ahead of the routing phases, adapt all upstream breaking seams cleanly, consolidate the 4 open Dependabot PRs (`#23`–`#26`), and audit `pydantic-monty 1.7.0` compatibility.
**Depends on**: Phase 25
**Requirements**: `DEPS-01`, `DEPS-02`
**Success Criteria** (what must be TRUE):
  1. `pyproject.toml` and `uv.lock` resolve cleanly on `strands-agents >=1.68.0`, `strands-harness >=0.6.0`, and `strands-agents-evals >=1.13.2`; `loop/subagent.py` and `tests/entry/test_subagent.py` are adapted to the SDK vended subagent tool (`#6088`) and graduated `ContextManager` (`#6509`), and default `manage_background_task` (`#6528`) works cleanly with `PolicyClassifier`, subagent clamping, and Ctrl-C teardown.
  2. `model/history.py` / `subagent.py` reasoning-signature handling is audited against `#6608`, `scripts/evals/` & `tests/evals/` pass on `strands-agents-evals >=1.13.2`, and all tracked upstream bridges (`#6510`, `#6521`, `#6522`/`#6525`, `#6480`–`#6484`) are re-verified (retiring any resolved upstream).
  3. Dependabot updates `#23` (`pyyaml 6.0.4`), `#24` (`pandas 3.1.1`), `#26` (`import-linter 2.17`), and `#25` (`openai 3.51.0` verified with `strands-agents[openai]` / `model/resolve.py` / `model/discovery.py`) are consolidated in `uv.lock`; `pydantic-monty 0.0.23 -> 1.7.0` is either upgraded cleanly or explicitly gated/deferred per `25.1-CONTEXT.md`, with full `pytest`, `tests/rig/`, `ruff`, `xenon --max-absolute B`, `lint-imports` (5/5), `uv lock --check`, and `D-24` green.

**Plans**: 2 plans

Plans:
**Wave 1**

- [x] `25.1-01-PLAN.md` — Tracer: lockstep Strands (`1.68.0` / `0.6.0` / `1.13.2`) + Dependabot `#23`–`#26` upgrade & breaking-seam adaptation (`#6088`, `#6509`, `#6528`) (`DEPS-01`, `DEPS-02`) (`90b7119`)

**Wave 2** *(blocked on Wave 1 completion)*

- [x] `25.1-02-PLAN.md` — `#6608` `providerData` provenance audit, `openai 3.51.0` & open-bridge verification, `strands-agents-evals 1.13.2` offline check, docs floor sync & full CI/rig gates (`DEPS-01`, `DEPS-02`) (`eae4b65`)

---

### Phase 26: Sandbox `box init`, Skills & Slash-Dispatch Hardening

**Goal**: Fix Strands Box config generation for `LITELLM_API_KEY`, cross-repo CLI virtualenvs, and writable `.venv` tool fallbacks, resolve skill ref/removal mismatches, and prevent uncaught `ValueError` crashes in slash dispatch.
**Depends on**: Phase 24
**Requirements**: `SANDBOX-03`, `SKILL-05`, `DISP-01`
**Source Todos**: [.planning/todos/done/2026-11-29-fix-sandbox-skills-and-dispatch-bugs.md](todos/done/2026-11-29-fix-sandbox-skills-and-dispatch-bugs.md) (8 bugs: 2 HIGH, 4 MEDIUM, 2 LOW — resolved)
**Success Criteria** (what must be TRUE):
  1. `init_box_config` emits `secret.ref = "env://LITELLM_API_KEY"` when `LITELLM_API_KEY` supplies `openrouter` (without `OPENROUTER_API_KEY`), includes the CLI's own venv in `[agent.filesystem].read` when targeting a separate repo with its own `.venv`, and `_first_non_writable_tool` continues searching `PATH` when a binary exists in writable `ws/.venv/bin`.
  2. `parse_github_spec("owner/repo@feature/foo")` parses slash-containing git refs cleanly, `SkillIndex.remove()` deletes by `entry.path.name` rather than `entry.name`, and `_lock.py` drift warnings never tell users to run `/skills remove` on a symlink.
  3. Bare `/skills marketplace`, `/init`, and `/memory revise` catch `ValueError` fail-soft without crashing `run_loop()`, and `/memory revise  Section  instr` parses with arbitrary whitespace.

**Plans**: 2 plans

Plans:
**Wave 1**

- [x] `26-01-PLAN.md` — Tracer: Strands Box `LITELLM_API_KEY` egress ref, full read-only cross-repo CLI venv wiring, `_first_non_writable_tool` `PATH` fallback, and `strands-agents/box v0.3.3` compatibility audit (`SANDBOX-03`) (`9293d76`)

**Wave 2** *(blocked on Wave 1 completion)*

- [x] `26-02-PLAN.md` — Slash-containing GitHub refs, containment-verified local skill removal, symlink drift warning alignment, fail-soft slash `ValueError` hardening + horizontal backport (`memory_review.py` & `loop/core.py`), `/memory revise` whitespace fix, todo archival & full CI gates (`SKILL-05`, `DISP-01`) (`39472fa`)

---

### Phase 27: Routing Setup, Same-Model Effort & Provider Endpoint Fixes

**Goal**: Fix all 11 routing & endpoint resolution bugs so `/route setup` generates working strategies out of the box, same-model routed effort actually updates `agent.model`, and custom `base_url` / `api_mode` / discovery behave consistently across providers.
**Depends on**: Phase 25, Phase 25.1
**Requirements**: `ROUTE-04`, `ROUTE-05`, `MODEL-10`
**Source Todos**: [.planning/todos/pending/2026-11-29-fix-routing-and-provider-endpoint-bugs.md](todos/pending/2026-11-29-fix-routing-and-provider-endpoint-bugs.md) (10 bugs) + [.planning/todos/pending/2026-11-29-fix-same-model-routed-effort-not-applied.md](todos/pending/2026-11-29-fix-same-model-routed-effort-not-applied.md) (1 bug)
**Success Criteria** (what must be TRUE):
  1. Same-model routed effort shifts (including single-candidate strategies and `/btw` side spawns) validate `pick.effort` via `validate_routed_effort()` and re-resolve `agent.model` whenever `pick.effort != current_effort` without cross-model history conversion churn.
  2. `/route setup` emits default `levels` and `litellm/openrouter/` IDs for OpenRouter selections; `/route validate` rejects empty/missing `levels`, unresolvable providers, and duplicate candidates/levels; `_openrouter_attempt` skips cleanly when `OPENROUTER_API_KEY` is unset (preserving prior engine failure diagnostics), and `chain_skip_notes` skips warning when `decision_model` is unset.
  3. `litellm/` custom `base_url` forwards resolved `LITELLM_API_KEY` / `OPENROUTER_API_KEY` into `client_args["api_key"]`; `api_mode: chat` with `OPENAI_BASE_URL` works across launch, `/model`, `/btw`, routing, and `subagent`; `/model litellm/<id>` validates via `resolve_harness_model()`; `first_run` accepts `litellm/openrouter/...` under `LITELLM_BASE_URL`; `model_capabilities.py` ignores falsy non-dict `match` entries; `discovery.py` lists custom OpenAI-compatible models and checks `ANTHROPIC_BASE_URL`/`META_BASE_URL`.

**Plans**: 3/3 plans complete (`27-VERIFICATION.md` PASSED)

- [x] [27-01-PLAN.md](phases/27-routing-setup-same-model-effort-provider-endpoints/27-01-PLAN.md) — Wave 1 (`MODEL-10`, `D-04`, `D-05`): Provider-scoped `litellm/` gateway API keys, `OPENAI_BASE_URL` + `api_mode: chat` across launch/`/model`/`subagent`, `/model` `resolve_harness_model()` validation, `first_run` `LITELLM_BASE_URL`, `model_capabilities` `match` guard, and `discovery` custom endpoints (`ed377dc`)
- [x] [27-02-PLAN.md](phases/27-routing-setup-same-model-effort-provider-endpoints/27-02-PLAN.md) — Wave 1 (`ROUTE-05`, `D-02`, `D-03`): `/route setup` `litellm/openrouter/` prefixing & auto-derived `levels`, strict `/route validate` + loader duplicate deduplication, and keyless `_openrouter_attempt` + `chain_skip_notes` fixes (`392df7b`)
- [x] [27-03-PLAN.md](phases/27-routing-setup-same-model-effort-provider-endpoints/27-03-PLAN.md) — Wave 2 (`ROUTE-04`, `MODEL-10`, `D-01`..`D-05`): Unconditional `validate_routed_effort()`, live same-model routed effort (`agent.model` + `/btw`), `/btw` `OPENAI_BASE_URL` `api_mode: chat` parity, docs sync, todo archival, and full CI gates (`c11451d`)

---

### Phase 28: Declarative Capabilities & Hard Pre-Filtering (vSR #5 & #1)

**Goal**: Consolidate fragmented model capabilities into one declarative `reasoning_families` capability table and deterministically pre-filter routing candidates by attachment modality and context-window fit before querying `DecisionModel`.
**Depends on**: Phase 27
**Requirements**: `ROUTE-06`, `ROUTE-07`
**Source Todos**: [.planning/todos/pending/2026-11-29-vsr-inspired-routing-and-effort-enhancements.md](todos/pending/2026-11-29-vsr-inspired-routing-and-effort-enhancements.md) (#5, #1)
**Success Criteria** (what must be TRUE):
  1. A single declarative capability/`reasoning_families` source drives effort level validation (eliminating Meta effort bypass and OpenAI family drift across `resolve.py` and `cost_context.py`), splits image vs document capability checks, and aligns streaming-tool flags and context windows.
  2. Zero-file-read `inspect_turn_attachments()` in `dispatch/attachments.py` detects image/document tokens and estimates `@file` text tokens via extension + `os.stat` without altering `ask_text` or weakening post-routing `prepare_turn_prompt()` enforcement.
  3. Before building `pick_model`, candidates unable to serve detected attachment modalities or fit `estimate_messages_tokens(agent.messages) + ask/attachment estimate` within `window_for()` are excluded deterministically (holding cleanly with a clear reason if zero candidates remain viable).

**Plans**: 3/3 plans complete (`28-VERIFICATION.md` PASSED)

- [x] [28-01-PLAN.md](phases/28-declarative-capabilities-hard-pre-filtering/28-01-PLAN.md) — Wave 1 (`ROUTE-06`, `D-01`): Declarative capability table (`REASONING_FAMILIES`, `OPENAI_PREFIX_EFFORT_SPECS`, `META_EFFORT_SPEC`, split `images`/`documents`, `NO_STREAMING_TOOLS_RULES`), expanded `model-capabilities.yaml` schema (`images`, `documents`, `effort_levels`), `supports_images`/`supports_documents`/`declared_effort_levels`, split `convert_history()`, and `cost/cost_context.py` `MODEL_LIMITS` alignment (`23e083a`)
- [x] [28-02-PLAN.md](phases/28-declarative-capabilities-hard-pre-filtering/28-02-PLAN.md) — Wave 1 (`ROUTE-07`, `D-02`): Zero-file-read `TurnAttachmentSignals` & `inspect_turn_attachments()` in `dispatch/attachments.py` reusing confinement/symlink/policy checks + `os.lstat` (`st.st_size // 4`) (`3ed6bdd`)
- [x] [28-03-PLAN.md](phases/28-declarative-capabilities-hard-pre-filtering/28-03-PLAN.md) — Wave 2 (`ROUTE-06`, `ROUTE-07`, `D-01`, `D-03`..`D-05`): Meta effort bypass closure, `RoutingTurnSignals` & deterministic pre-filtering (`80%` `AUTO_COMPACT_PCT` + modality, 1-survivor single-candidate & 0-survivor `"filter"` hold), split `prepare_turn_prompt()` / `fork_btw_history()`, main/`/btw` signal wiring, `docs/ROUTING.md` sync, and full CI gates (`9c127d9`)

---

### Phase 29: Smart Routing Economics, Escalation & 1-RTT Decisions (vSR #2, #3, #4)

**Goal**: Make routing session-aware via prefix-cache SAAR economics and privacy-safe multi-turn escalation metadata, and collapse model + effort selection into a single 1-RTT decision call while honoring all `docs/ROUTING.md` / vSR guardrails.
**Depends on**: Phase 28
**Requirements**: `ROUTE-08`, `ROUTE-09`, `ROUTE-10`
**Source Todos**: [.planning/todos/done/2026-11-29-vsr-inspired-routing-and-effort-enhancements.md](todos/done/2026-11-29-vsr-inspired-routing-and-effort-enhancements.md) (#2, #3, #4 — archived)
**Success Criteria** (what must be TRUE):
  1. `gate_model()` and `route_cost_delta()` incorporate prefix-cache locality (`cache_prices_for()`, accumulated `agent.messages` token count, and prompt-cache TTL decay via `last_turn_monotonic`), favoring `current_model` on near-ties and applying optional `switch_margin` hysteresis on warm contexts without violating restricted-module hygiene.
  2. `build_decision_state()` carries lightweight non-history turn-outcome signals (`prev_model`, `prev_effort`, `prev_turn_failed`, `consecutive_failures`) so short correction/retry asks escalate appropriately without sending conversation transcripts, tool results, or file contents.
  3. Multi-candidate routing sends `pick_model` + canonical `pick_effort` in 1 RTT across all 5 `DecisionModel` engines (snapping/validating against the picked candidate's `levels`, falling back to a 2nd call only when needed for non-standard level sets, and handling per-question uncertainty on `llm` so uncertain effort does not discard a confident model pick), with `docs/ROUTING.md` and `README.md` resynced and all `v2.1` todos archived.

**Plans**: 3/3 plans complete (`29-VERIFICATION.md` PASSED)

- [x] [29-01-PLAN.md](phases/29-smart-routing-economics-escalation-1-rtt-decisions/29-01-PLAN.md) — Wave 1 (`ROUTE-08`, `ROUTE-09`, `D-01`..`D-03`): SAAR warm prefix-cache economics (`<= 300s` & `>= 4,096` tokens), cache-sticky `gate_model()`, optional `switch_margin`, history-aware `route_cost_delta()`, and privacy-safe `prev_*` escalation metadata across main turns & `/btw` (`35935b9`)
- [x] [29-02-PLAN.md](phases/29-smart-routing-economics-escalation-1-rtt-decisions/29-02-PLAN.md) — Wave 1 (`ROUTE-10`, `D-04`, `D-05`): Transport-level per-question `allow_unlisted_choices` (`frozenset({"pick_effort"})`, fail-closed on non-collections) and per-question `Uncertain` preservation in `decision_result_to_engine_result()` (`362fb63`)
- [x] [29-03-PLAN.md](phases/29-smart-routing-economics-escalation-1-rtt-decisions/29-03-PLAN.md) — Wave 2 (`ROUTE-10`, `D-01`..`D-05`): Unified 1-RTT `{pick_model, pick_effort}` across all 5 engines, canonical union & level snapping, scoped Call-2 / `llm` double-`Uncertain` fallback, legacy 2-RTT test migration, `docs/ROUTING.md` & `README.md` sync, todo archival, and full CI gates (`bd6776b`)

---

## Progress

**Execution Order:** 24 → 25 → 25.1 → 26 → 27 → 28 → 29

| Phase | Plans Complete | Status | Completed |
|-------|----------------|--------|-----------|
| 24. Policy, Security & Symlink-Boundary Hardening | 2/2 | Complete | 2026-11-29 |
| 25. REPL Loop, Subagent, History, Cost & Session Stabilization | 3/3 | Complete | 2026-11-30 |
| 25.1. Strands Ecosystem Upgrade & Dependency Consolidation | 2/2 | Complete | 2026-11-30 |
| 26. Sandbox `box init`, Skills & Slash-Dispatch Hardening | 2/2 | Complete | 2026-12-01 |
| 27. Routing Setup, Same-Model Effort & Provider Endpoint Fixes | 3/3 | Complete | 2026-12-01 |
| 28. Declarative Capabilities & Hard Pre-Filtering (vSR #5 & #1) | 3/3 | Verified | 2026-12-01 |
| 29. Smart Routing Economics, Escalation & 1-RTT Decisions (vSR #2, #3, #4) | 3/3 | Verified | 2026-12-01 |
