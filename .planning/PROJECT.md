# Strands Code

## What This Is

Strands Code is a conversational coding CLI in the spirit of Claude Code and Codex CLI, built on the Strands harness. The user issues a series of asks; the CLI plans tasks and orchestrates subagents and tool calls to fulfill them. Its home turf is software engineering: speccing features, implementing them, writing and executing tests — with the agent able to "talk" to source code and do deep research when needed.

## Core Value

A single ask — spec it, build it, test it, open the PR — completes end to end without the user leaving the conversation.

## Current State

**Shipped `v1.0` (2026-10-16, archived 2026-11-21):** All 12 planned phases (41 plans, 129 tasks) shipped end-to-end under GSD Spec-Driven Development (`strands-harness 0.1.2` + `strands-agents 1.58.1`, gated 10-package CLI architecture, 1,549 tests in [RETROSPECTIVE.md](../docs/initial_build/RETROSPECTIVE.md)).

**Shipped `v2.0` (2026-11-28, archived `v2.0`):** All 13 `v2.0` phases (43 plans across Phases 13–23, plus `v1.0` Phases 1–12) shipped end-to-end on `strands-agents >=1.66.0` & `strands-harness >=0.5.0`, delivering native multi-provider APIs (`bedrock`, `bedrock-mantle`, `google`, `openai`, `anthropic`, `meta`, `litellm`), `DecisionModel` routing, deny-first remote skills marketplaces, Strands Box Linux OS containment, crash-isolated Monty Rust Python VM (`pydantic-monty`), `/help` + `@file`/`/file` + `/review`, `strands-agents-evals` red-team & regression suite, and a strict 7-layer DAG (`import-linter` 5/5 contracts, `xenon --max-absolute B` `CC <= 10`, `2,189` default tests, `PASSED` milestone audit). See `.planning/MILESTONES.md`, `.planning/INVARIANTS.md`, and `.planning/codebase/`.

**Shipped `v2.1` (2026-12-01, archived `v2.1`):** All 7 `v2.1` phases (18 plans across Phases 24–29 incl. inserted Phase 25.1; `22/22` requirements) burned down all 41 post-`v2.0` codebase bugs, upgraded lockstep to `strands-agents >=1.68.0` / `strands-harness >=0.6.0` / `strands-agents-evals >=1.13.2` (+ Dependabot `#23`–`#26`), unified provider endpoints & declarative model capabilities (`model/model_capabilities.py`), and delivered zero-file-read pre-filtering, SAAR prefix-cache economics, privacy-safe non-history escalation metadata, and 1-RTT joint `{pick_model, pick_effort}` routing across all 5 `DecisionModel` engines (`2,403` default tests, `5/5` `import-linter`, `xenon --max-absolute B`, `PASSED` milestone audit). See [.planning/MILESTONES.md](MILESTONES.md).

## Requirements

### Validated

- ✓ Code-generation-first agent (`CodeAgent` + `python_repl`) — existing
- ✓ Declarative domain bundles (`Toolkit`: libraries, preamble, usage guidance, domain symbols) — existing
- ✓ Swappable execution backends (sandboxed default, unrestricted local, remote AgentCore) — existing
- ✓ Rich terminal rendering + Bedrock token/cost metrics — existing
- ✓ Reproducible `uv` toolchain + CI quality gates (`ruff`, `xenon`, `import-linter`) + 1,549-test suite — Phase 12
- ✓ Conversational task loop + file-local session resume by UUID (`--session-id`, `/resume`, `/rename`, `/forget`) — Phase 1
- ✓ File/Edit/Shell surface + grep-first code understanding (`/search`) + `/diff` gated edits — Phase 2
- ✓ Deny-first approval gate (`ApprovalBroker`) + standing TOML `/policy` rules — Phase 3
- ✓ Plan / Act modes with `/approve` handoff + `/mode` cycling + anytime steering + Ctrl-C cancel — Phase 4
- ✓ Manual `/model` switching across providers (Bedrock, Anthropic, OpenAI, local) — Phase 5 (idle-only swap, switch-first convert, mid-turn refusal, verbatim ARNs)
- ✓ Cost/token display per session and task — Phase 5 (usage line, `/cost`, live price/window almanac; display-only, no enforcement)
- ✓ Context controls `/compact`, `/clear`, `/context` + 80% auto-compact — Phase 5 (pair-atomic, tool pairs never split)
- ✓ Local skills: load from `./.agent/skills`, invoke as `/<name>`, autocomplete + `/skills` manage — Phase 6 (built-ins win collisions, `namespace:skill` prefixes, trailing-text input, typed-name match echo)
- ✓ Repo memory file: dual `STRANDS.md` + `.agent/MEMORY.md` auto-load, `/init` scan-draft, `/memory` curate/approve + NL revise rounds — Phase 6 (.agent wins, curate-by-default, auto-reload, flush on exit)
- ✓ Markup-safe transcript: hostile `[...]` content renders literally, never crashes — Phase 6 UAT (print_plain, markup off; supersedes WR-06 escape)
- ✓ Side questions via a `/btw`-style escape answered by a spawned subagent, main task untouched — Phase 7 (parallel side agent, shared tagged deny-first gate, fenced blocks, FIFO queue, Ctrl-C chooser, multiplexed idle delivery)
- ✓ Decision-model routing with manual override kept — Phase 8 (per-ask model + effort selection via OpenRouter/Ollama engines, calibration, chain/preflight/retry)
- ✓ Native TypeSafe Jev decision engine alongside OpenRouter and Ollama — Phase 9 (user-ordered engines, live-ping validate, computed $0.042/1M spend, 20-probe calibration)
- ✓ Provider-reported turn spend for main turns (OpenRouter actuals + Bedrock/offline estimated split) — Phase 10
- ✓ Opt-in CodeAct action interface (`--codeact`, `/codeact`: `tool|code|both`) with whole-block approval — Phase 11
- ✓ Structural review + 10-package CLI breakup + OKF dead-example removal — Phase 12
- ✓ GitHub flows via general tool competence (`gh` + shell covers issues/PRs/CI; small `/review` slash deferred to v2) — covered v1.0
- ✓ **UPSTREAM-01**: `strands-agents >=1.66` & `strands-harness >=0.5` resync, `InjectedBlock` + `Model.model_info` window/token support, `#5166`/`#5158` retirement, `_NO_STREAMING_TOOLS` unary mode — Phase 13 (resynced Phase 16)
- ✓ **MODEL-06**: First-class `google/` Gemini (`gemini` extra, zero-AWS Box-compatible startup, `reasoningSignature`/`_vendor_family`, `litellm_entry`, Google AI Ultra docs) — Phase 14
- ✓ **MODEL-07 / MODEL-08**: First-class native `openai/` (Responses API) & `anthropic/` (Messages API) with cache-aware inclusive/exclusive `/cost`, live `/v1/models` discovery, `ProviderConfig.api_mode` & scoped `base_url`, thinking/SummaryBlock isolation, and OpenAI effort guards (`#6522`) — Phase 15 (resynced Phases 16 & 19.2)
- ✓ **MODEL-09**: First-class Meta Model API (`api.meta.ai` / Muse) thin adapter (`#6521`), `MODEL_API_KEY` preflight, discovery, multimodal `_MEDIA_LESS` fix, contributor cache `/cost` — Phase 16
- ✓ **UPSTREAM-02**: `routing/` 5-engine convergence onto `strands.decisions.DecisionModel` preserving `apply_model_action`, `0.62`/`0.04` gate, two-call effort flow & `/cost` lanes — Phase 17
- ✓ **SKILL-03**: Remote skills marketplaces + `./.agent/skills-lock.json` SHA-256 pinning into `./.agent/skills-marketplaces/` under deny-first safeguards — Phase 18
- ✓ **SANDBOX-01**: Strands Box (`v0.3.1+`) Linux wrapper (`box.toml` + Dogwood `policy.dw`, 8+1 egress profiles, temporal MFOTL rule under scoped `D-05` revisit, `STRANDS_BOX=1` `codeact_shell`) — Phase 19
- ✓ **HARDEN-01**: Direct `PolicyGateHandler(InterventionHandler)` + `policy/core.py` P0 security hardening, shared `platform_io.py` `0o600`/symlink-safe persistence, `ui/console.py` sanitization, `CurateQueue`/`/btw`/`subagent` fixes — Phase 19.1
- ✓ **PARITY-01**: Session-sticky toggle unification + `config.yaml` consolidation, `/diff`/`/resume` UX parity, sole `engine.order` 5-engine `/route` & `/cost` parity, `bedrock-mantle`/OpenAI effort parity, `requires-python >=3.11`, hermetic `conftest.py` & CI extras — Phase 19.2
- ✓ **SANDBOX-02**: Crash-isolated Rust Python VM (`pydantic-monty`) across all 3 CLI REPL/CodeAct sites with host callbacks, resource caps, worker teardown & Box alignment — Phase 20
- ✓ **LOOP-06 / TOOL-05 / REVIEW-01**: Declarative `/help`, gitignore-confined `@file` / `/file` attachments (`"document"` conversion + 3-site `RejectCallerToolUseHook` CVE-2026-18830 guard), and read-only `/review` (`<untrusted_git_diff>`) — Phase 21
- ✓ **EVAL-01**: Automated behavioral & Crescendo/GOAT/PAIR red-team suite on `strands-agents-evals >=1.10` under `scripts/evals/` & `tests/evals/` — Phase 22
- ✓ **STRUCT-02 / CLEANUP-02**: Strict 7-layer DAG (`5` `import-linter` contracts), hard-split of 6 >1,500-LOC monoliths, `xenon --max-absolute B` (`CC <= 10`) repo-wide, `ContextManager` auto-compaction, `D-09` DRY leaves & doc/codebase-map resync — Phase 23
- ✓ **SEC-01..SEC-04**: Policy exact-file scope isolation, strict read-only `git fetch` allowlist, unified `env -S<payload>` + POSIX assignment `[[deny]]` unwrapping across `codeact_shell` & `shell`, and symlink-boundary parity (`platform_io`, `@file` attachments, `scan_repo`) — Phase 24
- ✓ **LOOP-07 / LOOP-08 / COST-03 / HIST-01 / SESS-02**: Parallel/nested subagent Monty cleanup, `/btw` subagent Ctrl-C cancel & exit ordering, memory `revise` + failed Plan guard, binary-safe token estimation & Bedrock alternation compaction, nested `toolResult` / forked media conversion & `#6608` reasoning parity, and `fcntl.flock` `SessionIndex` concurrency safety — Phase 25
- ✓ **DEPS-01 / DEPS-02**: Lockstep `strands-agents >=1.68.0` / `strands-harness >=0.6.0` / `strands-agents-evals >=1.13.2` (`#6088`, `#6509`, `#6528`, `#6608`), Dependabot `#23`–`#26` (`pyyaml 6.0.4`, `pandas 3.1.2`, `import-linter 2.17`, `openai 3.61.0`), and documented `pydantic-monty==0.0.23` harness pin — Phase 25.1
- ✓ **SANDBOX-03 / SKILL-05 / DISP-01**: Dynamic `openrouter` `LITELLM_API_KEY` egress ref & read-only cross-repo CLI venv in Strands Box, slash-containing GitHub `@ref` specs + containment-verified local skill removal + symlink drift message parity, and fail-soft slash `ValueError` handling — Phase 26
- ✓ **ROUTE-04 / ROUTE-05 / MODEL-10**: Live same-model routed effort switching (`apply_switch`), `/route setup` `litellm/openrouter/` prefixing & `default_levels_for_model()`, strict `/route validate`, keyless `_openrouter_attempt` diagnostics, and unified `litellm/` gateway keys + `OPENAI_BASE_URL` `api_mode: chat` across all 5 active call sites + custom discovery — Phase 27
- ✓ **ROUTE-06 / ROUTE-07**: Single declarative `model/model_capabilities.py` table (closing Meta effort bypass & OpenAI `MODEL_LIMITS` drift, split `images`/`documents`) + zero-file-read `inspect_turn_attachments()` & deterministic 80% context/modality pre-filtering — Phase 28
- ✓ **ROUTE-08 / ROUTE-09 / ROUTE-10**: SAAR warm prefix-cache economics (`<= 300s` & `>= 4,096` tokens, hysteresis & `_MARGIN_EPS`), privacy-safe non-history `prev_*` escalation metadata, and unified 1-RTT `{pick_model, pick_effort}` routing with level snapping & per-question `Uncertain` preservation across all 5 engines — Phase 29

### Active

None — run `/gsd-new-milestone` to define next milestone requirements (see `Future (v2.2+)` below and archived [v2.1 Requirements](milestones/v2.1-REQUIREMENTS.md)).

### Future (`v2.2+`)

- **SKILL-04**: MCP server config via `create_harness(mcp_servers=...)`
- **LOOP-05**: Non-interactive headless / JSON output mode for scripts and CI
- **TOOL-06**: Export trimmed session content via `/copy`
- **MODE-03 / REVIEW-02**: Fast/thorough effort presets and headless/CI review modes

### Out of Scope

- Persistent semantic code index in v1 — grep-first is enough to start; index is its own later phase
- Enforced token budgets — display only; halting on cost is deferred
- Fully automatic model routing with no override — Phase 8 routing proposes, manual switching + explicit override always win
- AgentCore as a required path — stays an opt-in backend; defaults are local
- Consumer OAuth piggybacking on Gemini CLI / Code Assist — violates Google ToS; personal Google AI Pro/Ultra plans already include monthly Google Developer Program credits (\$10–\$100/mo) usable via a standard AI Studio API key
- Semantic response cache (HNSW / Redis, vSR) — coding sessions mutate local files; cached answers to paraphrased asks go stale
- Envoy `ExtProc` / proxy sidecar / `HaluGate` (vSR) — server-side multi-tenant infra; out of scope for a `uv`-installed local CLI with `PolicyGateHandler`, `DiffGate`, and `ToolUseGuard`
- Keyword or prompt-length heuristics for model selection (vSR) — violates `docs/ROUTING.md` ("short asks can still mean deep work"); deterministic filters apply strictly to hard capability/context limits

## Context

- Forked from `aws-samples/sample-strands-code-agent` (library); the CLI is new construction on top. Upstream remote configured for refreshes (byproduct-only PRs when mutually useful).
- Direction and competitive analysis: `docs/competitive-gap-analysis.md`. Ecosystem v2 brief: `.planning/research/V2-ALIGNMENT.md`. Codebase map: `.planning/codebase/`.
- `v1.0` shipped on `strands-harness 0.1.2` and `strands-agents 1.58.1` (`strands-agents>=0.1.0`, `strands-harness>=0.1`); `v2.0` moved to `strands-agents >=1.66.0` & `strands-harness >=0.5.0`; `v2.1` targets `strands-agents >=1.68.0`, `strands-harness >=0.6.0`, and `strands-agents-evals >=1.13.2` (with `pydantic-monty==0.0.23` pinned by harness). Both remain flagged Experimental upstream — keep wrappers thin.
- Harness `context_manager` (`auto`/`agentic`/off) and presets cover context handling; `memory={"stores": [...]}` seam covers memory tiers, with local markdown the only backend (Hindsight and OpenViking evaluated and rejected in Phase 12).
- `pyproject.toml` moved to package version `0.6.0` and `requires-python >=3.11` during `v2.0` convergence.

## Constraints

- **Tech stack**: Python >=3.11, `uv` toolchain, Strands SDK + harness — pad the CLI, don't fork the platform (no TypeScript dependency); `xenon --max-absolute B` (`CC <= 10`) & 5 `import-linter` contracts enforced in CI
- **AWS posture**: AWS-optional, never AWS-required; `agentcore` stays an optional extra with lazy imports
- **Compatibility**: no upper pins during the experimental phase; resync upstream deliberately, not continuously

## Key Decisions

| Decision | Rationale | Outcome |
|---|---|---|
| Harness-first, gaps-only | Rebuilding sessions/memory/skills/context would duplicate tested upstream defaults | ✓ Good (v1.0) |
| Keep this fork, depend on the monorepo | Fork is the product differentiator; monorepo is the platform | ✓ Good |
| Grep-first code understanding | Persistent index is a project of its own; agentic grep ships sooner | ✓ Good (v1.0) |
| Plan/Act as the v1 mode | Closest to proven competitor behavior; effort presets can layer on later | ✓ Good (v1.0) |
| Anytime-steering + subagent side questions | Matches Codex/Muse Code UX the user prefers over command-gated steering | ✓ Good (v1.0) |
| Token display without budgets | Visibility first; enforcement is a policy decision for later | ✓ Good (Phase 5: display-only + static kill-switch) |
| /memory curates, never edits (NL revise rounds) | Hand-editing inside the CLI rejected; harness proposes, user approves/revises in words (Phase 4 grammar reuse) | ✓ Good |
| D-13 as accept-echo, not inline highlight | Same decision value without prompt_toolkit lexer surgery | ✓ Good |
| Dual memory file, .agent wins, corrupt-tolerant | Root STRANDS.md for interop, owned .agent/MEMORY.md wins; corrupt frontmatter keeps body + note, never crashes | ✓ Good |
| Switch-first convert, mid-turn slash refusal | Convert-then-switch crashed on ARNs; mid-turn /model derailed writes — swap before convert, refuse slash mid-turn | ✓ Good |
| Automatic most-precise-first pricing + provenance | No (a)/(b) source toggle; Price List → OpenRouter → LiteLLM layering with source line | ✓ Good |
| Approval prompts served on main thread (ApprovalBroker) | SDK invokes ask in its event-loop worker, where stdin reads park on Ctrl-C and asyncio.run cannot nest; worker aborts via TurnCancelled | ✓ Good |
| Denials never cover batch signatures | Deny-marked-covered let model retries execute silently in-turn (fail-open); only approvals cover, denials re-prompt | ✓ Good |
| Owned AgentSkills + refresh-on-reload | Harness registry is load-once; CLI reload left it stale and models refused reloaded skills — owned instance refreshed first, both-stale-or-both-fresh | ✓ Good (live-verified) |
| Markup-safe printing, markup off | Dynamic transcript text through Rich markup parsing crashed sessions (WR-06 class); print_plain renders verbatim, styling via kwarg | ✓ Good |
| Explicit invocation frames skill trust | Absolute untrusted marker made models refuse invoked skills; invocation is the trust signal, distrust scoped to embedded third-party directives, gate stays hard control | ✓ Good (live-verified) |
| Side channel shares the main deny-first gate (tagged [main]/[btw]) | Separate gates would double-prompt and split batch coverage; tags from event.agent identity keep attribution on every prompt | ✓ Good (live-verified, Phase 7) |
| Side agent via create_harness rebuild, not agents-as-tools | Helper-agent pattern couldn't share gate/model/memory; rebuild over stashed kwargs + forked history keeps one policy surface | ✓ Good (Phase 7) |
| D-14 append-back: side exchange lands in main history at boundary | One conversation matches the user mental model; fences + /btw identity preserve attribution | ✓ Good (live-verified, Phase 7) |
| User-ordered decision engines, native-first when keyed | Fixed priority couldn't express key-absent fallback; ordered list + live-ping validate keeps setup honest | ✓ Good (Phase 9) |
| Native spend computed code-side at published rate | Native usage carries no cost field; input×$0.042/1M with a computed-rate marker beats silent $0 | ✓ Good (Phase 9) |
| Direct `PolicyGateHandler(InterventionHandler)` keyed by `id(agent)` | Replaces legacy `PolicyHumanInTheLoop` + `DENY:` smuggling + global `_ACTIVE`; enables per-agent `read_only_agents` and safe `/btw`/`subagent` concurrency | ✓ Good (Phase 19.1) |
| Crash-isolated `pydantic-monty` Rust Python VM in `strands_code_cli` | Eliminates in-process `smolagents` memory tampering across all 3 CLI REPL sites while keeping `strands_code_agent/` byte-pristine (`D-24`) | ✓ Good (Phase 20) |
| Scoped `D-05` revisit for external host-side Dogwood inside Strands Box | Allows deterministic OS-level `policy.dw` egress/temporal enforcement underneath Python HITL while keeping in-process CLI rules TOML+Python only | ✓ Good (Phase 19) |
| Converge routing transports onto `DecisionModel` keeping `apply_model_action` | Reuses upstream `strands.decisions` transports while preserving `convert_history()`, `RichHistory`, `0.62`/`0.04` gating, and hold-on-failure | ✓ Good (Phase 17) |
| Strict 7-layer DAG (`5` `import-linter` contracts) + `xenon --max-absolute B` | Eliminates inter/intra-package cycles, keeps all 6 monoliths hard-split with zero facades, and enforces `CC <= 10` across CLI, tests, and scripts | ✓ Good (Phase 23) |
| Strict read-only `git fetch` allowlist + shared `env -S` unwrapping | Closes abbreviated `--upload=`/`+` refspec & bundled `env -S` `[[deny]]` bypasses identically across `codeact_shell` and `shell` | ✓ Good (Phase 24) |
| Lockstep Strands `1.68.0`/`0.6.0` upgrade keeping `pydantic-monty==0.0.23` pin | Adopts `#6088`/`#6509`/`#6528`/`#6608` cleanly without fighting upstream `strands-harness` dependency metadata | ✓ Good (Phase 25.1) |
| Declarative `model_capabilities.py` + zero-file-read pre-filtering | Single source of truth closes Meta effort bypass & `MODEL_LIMITS` drift while excluding impossible candidates before `DecisionModel` without reading file contents | ✓ Good (Phase 28) |
| SAAR warm prefix-cache economics, privacy-safe `prev_*` escalation & 1-RTT routing | Cuts routing overhead to 1 RTT across all 5 engines while preserving prefix caches (`<= 300s`, `>= 4,096` tok), hysteresis (`_MARGIN_EPS`), and restricted-module privacy/hygiene | ✓ Good (Phase 29) |

## Evolution

This document evolves at phase transitions and milestone boundaries.

**After each phase transition** (via `$gsd-transition`):
1. Requirements invalidated? → Move to Out of Scope with reason
2. Requirements validated? → Move to Validated with phase reference
3. New requirements emerged? → Add to Active
4. Decisions to log? → Add to Key Decisions
5. "What This Is" still accurate? → Update if drifted

**After each milestone** (via `$gsd-complete-milestone`):
1. Full review of all sections
2. Core Value check — still the right priority?
3. Audit Out of Scope — reasons still valid?
4. Update Context with current state

---
*Last updated: 2026-12-01 — Milestone v2.1 shipped & archived (Phases 24–29)*
