# Roadmaps & Milestones

## Milestones

- ✅ **v1.0 Conversational Coding CLI** — Phases 1–12 (shipped 2026-10-16) — [Archive](milestones/v1.0-ROADMAP.md)
- ✅ **v2.0 Ecosystem Alignment, Marketplaces, Sandbox & Evals** — Phases 13–23 (completed 2026-11-28)

---

## Overview (`v2.0`)

`v2.0` brings `strands-code` into alignment with the evolved Strands ecosystem (`strands-py >=1.66`, `harness-py >=0.5.0`, `strands-agents/box` Linux, `pydantic-monty`, `strands-agents-evals >=1.10`), adds first-class Google AI Gemini support (compatible with personal Google AI Ultra Developer Program credits), first-class native OpenAI, Anthropic, and Meta (`api.meta.ai` / Muse) API support, and provider-aware startup, introduces deny-first remote skills marketplaces with SHA/hash lockfiles, layers Strands Box OS containment beneath a hardened single-HITL `PolicyGateHandler` (`19.1`) and CLI/routing/provider/packaging parity (`19.2`) alongside a crash-isolated Monty Rust Python VM (`20`), delivers `/help` + `@file` + `/review` (`21`), validates everything with an automated `strands-evals` regression & red-team suite (`22`), and closes with a `v2.0` structural review & hygiene pass (`23`).

## Phases

- [x] **Phase 13: Upstream SDK & Harness Resync** — Lock `strands-agents >=1.65` & `strands-harness >=0.4`, retire `#5166`/`#5158` workarounds, adapt `InjectedBlock` & `Model.model_info`, enable non-streaming Bedrock Llama tools (completed 2026-11-21)
- [x] **Phase 14: First-Class Google Gemini & Provider-Aware Startup** — `gemini` extra, Box-compatible provider-aware preflight, cross-provider `reasoningSignature` & `_vendor_family` fixes, `/model` Gemini discovery, `/cost` tables, AI Studio Ultra credit docs (completed 2026-11-22)
- [x] **Phase 15: First-Class Native OpenAI & Anthropic APIs** (`#17`, `#22`) — `openai` & `anthropic` extras, cache-aware `/cost` & context `%`, `caching`/`web_search` switch preservation, live `/v1/models` discovery & Anthropic metadata cache, API mannerisms, UAT & docs
- [x] **Phase 16: First-Class Meta Model API (`api.meta.ai` / Muse) & Upstream Enablement** (`#21`) — Live `/v1/responses` vs `/v1/messages` probe, upstream `strands-agents/harness-sdk` `meta/` proposal, thin `meta/` adapter, `MODEL_API_KEY` preflight, `/model` discovery, multimodal `_MEDIA_LESS` fix & contributor cache `/cost`
- [x] **Phase 17: Decision Routing Convergence (`DecisionModel`)** — Migrate `routing/` engine transports onto `strands.decisions.DecisionModel` while preserving `apply_model_action`, `0.62`/`0.04` gate, two-call effort flow & `/cost` actuals
- [x] **Phase 18: Skills Marketplaces & Lockfile Installer** — `/skills marketplace|browse|install|update|sync|remove`, `./.agent/skills-marketplaces/` + `./.agent/skills-lock.json`, dynamic `<ns>:` completion & deny-first supply-chain guards (completed 2026-11-24)
- [x] **Phase 19: Strands Box Linux Sandbox Floor & Dogwood Policy** — `box.toml` + `policy.dw` generator, 8-provider + `--allow-github-skills` egress profiles, temporal Dogwood rule + scoped `D-05` revisit, `STRANDS_BOX=1` `codeact_shell` alignment & Ubuntu 24.04 AppArmor docs (completed 2026-11-25)
- [x] **Phase 19.1: Policy Gate, Persistence & Concurrency Hardening** *(INSERTED)* — Direct `PolicyGateHandler(InterventionHandler)` (`id(agent)` + per-agent `read_only_agents`), `policy/core.py` P0 bypass fixes (`is_fetch_get`, TOML escaping, `read` deny/scope, `trust_delegated`, `BatchState`, `effective_roots`, protected `.agent/`+`.git/`+`.env*`, live harness `KNOWN_TOOLS`), shared atomic `mkstemp`/`0o600`/symlink persistence helper, shared `ui/console.py`, and `CurateQueue`/`/btw`/`subagent` fixes (completed 2026-11-25)
- [x] **Phase 19.2: CLI, Routing/Cost, Provider & Packaging Parity** *(INSERTED)* — Session-sticky toggles + `config.yaml` consolidation (retiring `diff.yaml`, `memory.yaml`, `/diff approve-each`, redundant aliases), `/resume`/`--session-id` prefix parity, retiring `engine.primary` + 5-engine `/route setup` + `/cost` lanes + `_route_pre_turn` fix, `bedrock-mantle/`/`base_url`/discovery + OpenAI/`bedrock-mantle` per-model effort parity (`#6522`/`#6525` forward-compat + retirement bridge), `requires-python >=3.11`, `httpx`/`ollama`/`_SDK_EXTRA_HINTS`, hermetic `conftest.py` & CI extras (completed 2026-11-27)
- [x] **Phase 20: Monty Python VM for `python_repl` & CodeAct** — Crash-isolated Rust Python VM (`pydantic-monty`) replacing in-process `smolagents` in `strands_code_cli`, explicit host callbacks (`read`/`write`/`edit`/`shell`), memory/timeout caps, worker teardown, `box.toml` compatibility & optional Strands Box Monty alignment (completed 2026-11-27)
- [x] **Phase 21: CLI Ergonomics (`/help`, `@file` / `/file`, `/review`)** — Isolated UX modules respecting `xenon C <= 20`, `"document"` history conversion & Python-collected read-only `/review` (completed 2026-11-28)
- [x] **Phase 22: Strands Evals & Red-Team Suite** — `strands-agents-evals >=1.10` in `scripts/evals/` + `tests/evals/`, offline CI trajectory/canary invariants + `@pytest.mark.integration` `ActorSimulator` & Crescendo/GOAT/PAIR red-teaming (completed 2026-11-28)
- [x] **Phase 23: v2.0 Structural Review + Hygiene** — 7-layer DAG untangling & 5 `import-linter` contracts, breakup of 6 oversized modules & repo-wide `xenon --max-absolute B` (`CC <= 10`), dead `v1.0` shim sweep, DRY consolidation onto `platform_io`, and repo-wide doc/codebase-map resync (completed 2026-11-28)

---

## Phase Details

### Phase 13: Upstream SDK & Harness Resync

**Goal**: Re-base `strands-code` cleanly onto `strands-agents >=1.65` and `strands-harness >=0.4.0`, closing the Phase 4 cross-family restore blocker and adopting native `ModelInfo` and `InjectedBlock` contracts without breaking existing CLI guarantees
**Depends on**: Milestone `v1.0`
**Requirements**: `UPSTREAM-01`
**Success Criteria** (what must be TRUE):
  1. `uv.lock` resolves `strands-agents >=1.65.0` and `strands-harness >=0.4.0` with all existing unit/contract suites passing (`pytest tests/ -q`, `ruff`, `xenon`, `import-linter`)
  2. Resuming a persisted Opus/reasoning session onto a non-reasoning Bedrock model succeeds via `#5166` / `drop_block` without `ValidationException`, while explicit `/model` switches continue preserving `[Thinking trace]` text
  3. `estimate_messages_tokens` and `canonical_prefix_hash` account for `InjectedBlock` (`{"injected": {"text": ...}}`), `window_for()` consults `model.model_info.limits.context_window` before `MODEL_LIMITS`, Bedrock `_NO_STREAMING_TOOLS` models instantiate with `streaming=False`, and `todos` plugin removal leaves zero prompt surprises

**Plans**: 2 plans

Plans:
**Wave 1**

- [x] `13-01-PLAN.md` — Tracer: lockfile & floor bump (`strands-agents>=1.65.0`, `strands-harness>=0.4.0`) plus `InjectedBlock` accounting (`31ecc3e`)

**Wave 2** *(blocked on Wave 1 completion)*

- [x] `13-02-PLAN.md` — SDK `model_info` windows, Bedrock unary tool mode (`streaming=False`), and hybrid session restore + gates (`8c8b70f`)

### Phase 14: First-Class Google Gemini & Provider-Aware Startup

**Goal**: Make `google/` Gemini models first-class across startup, `/model`, reasoning/effort routing, and `/cost` without requiring AWS credentials or violating `Strands Box` phantom/egress assumptions
**Depends on**: Phase 13
**Requirements**: `MODEL-06`
**Success Criteria** (what must be TRUE):
  1. Launching `strands-code` with `GOOGLE_API_KEY`, `GEMINI_API_KEY`, Vertex ADC, or `OPENROUTER_API_KEY` succeeds with zero AWS credentials configured, checking non-empty key presence only (never vendor key prefixes) and skipping `sts.get_caller_identity()` when `STRANDS_BOX=1`
  2. Switching between `google/gemini-*` and Anthropic/OpenRouter (`LiteLLMModel`) strips `toolUse["reasoningSignature"]` on cross-vendor switches while preserving it in `RichHistory`, `_vendor_family("gemini-2.5-pro")` groups under `("google", "gemini")`, and `supports_reasoning("google/...")` delegates to `_harness_supports_thinking`
  3. `/model` discovers `google/` models when keyed (`gemini` extra), `live_pricing.litellm_entry` resolves `gemini/<tail>`/`<tail>` pricing & context windows, and `docs/QUICKSTART.md` documents the Google AI Studio + Google AI Ultra (\$40–\$100/mo Developer Program credit) setup

**Plans**: 3 plans

Plans:
**Wave 1**

- [x] `14-01-PLAN.md` — Tracer: `gemini` optional extra, Box-compatible provider-aware preflight, Vertex conflict gate, ambient auto-pick & `--model` CLI flag (`947c5a7`)

**Wave 2** *(blocked on Wave 1 completion)*

- [x] `14-02-PLAN.md` — `GeminiModel` `reasoningSignature` stripping, `_vendor_family` fix, Gemini 2.5 thinking guard, credential-gated `/model` discovery & `/cost` tables (`52b0963`)
- [x] `14-03-PLAN.md` — Repeatable `driver.py g1` UAT rig, `docs/QUICKSTART.md` Ultra credit guide, upstream Gemini 2.5 issue draft & full CI gates (`a2395d4`)

### Phase 15: First-Class Native OpenAI & Anthropic APIs

**Goal**: Make native `openai/` (Responses API) and `anthropic/` (Messages API) first-class across packaging, startup, `/model`, caching, `/cost` & context accounting, API mannerisms, and live verification without leaking choices or credentials to other providers
**Depends on**: Phase 14
**Requirements**: `MODEL-07`, `MODEL-08`
**Tracks**: `CsabaConsulting/strands-code#17`, `CsabaConsulting/strands-code#22`
**Success Criteria** (what must be TRUE):
  1. `pyproject.toml` declares `openai = ["strands-agents[openai]", "openai>=2.0.0"]` and `anthropic = ["strands-agents[anthropic]"]` with matching `_SDK_EXTRA_HINTS`; `apply_switch()` and `/route` preserve `caching` and native `web_search` on switches; and `live_pricing.litellm_entry()` resolves bare-tail native OpenAI/Anthropic IDs alongside updated static fallbacks (`GPT-5.4`/`5.6`/`6`/`6.1`, `o3`/`o4-mini`, `Claude 5.5`, `Fable 5.2`)
  2. `/cost` and context `%` accurately account for `cacheReadInputTokens` and `cacheWriteInputTokens` (handling Anthropic's exclusive `input_tokens` vs OpenAI's inclusive `input_tokens`), while credential-gated `GET /v1/models` discovery (caching Anthropic's live `max_input_tokens`, `max_tokens`, `capabilities`, `retires_at`) and `_vendor_family()` cleanly group `openai` and `anthropic` models
  3. Provider mannerisms and switch safety are guarded and verified via repeatable `scripts/uattest/` scenarios and `docs/QUICKSTART.md`: non-reasoning / subset-effort OpenAI guards and Responses-compatible `base_url` handling; Anthropic `anthropic-version: 2026-10-21` / `max_tokens` / PDF-text doc limits / `SummaryBlock` & `temporary_messages` / cross-provider Bedrock↔Direct thinking-signature gating; plus documented API extras (`use_native_token_count`, `prompt_cache_retention`/`options`, `service_tier`)

**Plans**: 3 plans

Plans:
**Wave 1**

- [x] `15-01-PLAN.md` — Tracer: `openai` (`openai>=2.0.0`) & `anthropic` extras, `_SDK_EXTRA_HINTS`, `first_run` helpers + bumped ambient defaults, switch `caching`/`web_search` preservation & harness-preserving `base_url` + opt-in `api_mode: chat` (`27bedc5`)

**Wave 2** *(blocked on Wave 1 completion)*

- [x] `15-02-PLAN.md` — Cache-aware inclusive/exclusive `/cost` & compact cache display, bare-tail `litellm_entry` & 24h Anthropic metadata cache, `same_provider` thinking & `SummaryBlock` safety, `_vendor_family` grouping, `configure_openai_for_model` guard & credential-gated live `/model` discovery (`15d98a4`)

**Wave 3** *(blocked on Wave 1 & Wave 2 completion)*

- [x] `15-03-PLAN.md` — Repeatable `driver.py o1` / `an1` UAT rigs + offline rig contracts, `docs/QUICKSTART.md` OpenAI/Anthropic guides, held upstream OpenAI reasoning-guard draft & all 6 CI gates (`eeceb59`, rig updates `b102735`, `3b8ab4f`)

### Phase 16: First-Class Meta Model API (`api.meta.ai` / Muse) & Upstream Enablement

**Goal**: Deliver first-class support for Meta's Model API (`https://api.meta.ai/v1` — Muse Wonder, Muse Spark, contributor tiers, and Muse Ember) while driving upstream `meta/` provider & Muse `model_info.json` enablement in `strands-agents/harness-sdk`
**Depends on**: Phase 15
**Requirements**: `MODEL-09`
**Tracks**: `CsabaConsulting/strands-code#21`, `strands-agents/harness-sdk#6521`, `docs/upstream/harness_issue_meta_model_api.md`
**Success Criteria** (what must be TRUE):
  1. An empirical live probe validates `https://api.meta.ai/v1` (`/v1/responses` vs `/v1/messages`, `prompt_cache_key`/`prompt_cache_options` tolerance, encrypted reasoning replay, `GET /v1/models`), and a held follow-up empirical probe comment (`docs/upstream/harness_comment_6521_meta_probe.md`) is drafted for human review before posting to `strands-agents/harness-sdk#6521`
  2. `strands-code` ships a thin, retireable `meta/` adapter backed by `OpenAIResponsesModel` (`https://api.meta.ai/v1`), `meta` extra + `_SDK_EXTRA_HINTS["meta"]`, Box-compatible `MODEL_API_KEY`/`META_API_KEY`/`META_BASE_URL` zero-AWS preflight (`meta/muse-spark-1.3-contributor` ambient default ordered `Google -> Anthropic -> OpenAI -> Meta -> OpenRouter -> Bedrock`), credential-gated `GET /v1/models` discovery with `("meta", "muse")` grouping, and scoped `_MEDIA_LESS` rules so multimodal Muse retains media support while Bedrock Llama remains protected
  3. Cache-aware `/cost` resolves `meta/muse-*` cached/uncached rates (LiteLLM bundled + static fallbacks including `muse-ember-1.0` & `-contributor` 50× cached discount) and 1M context windows, backed by a repeatable `scripts/uattest/` (`driver.py m1`) live UAT scenario and `docs/QUICKSTART.md` guide
  4. `pyproject.toml` and `uv.lock` resync onto `strands-agents>=1.66.0` and `strands-harness>=0.5.0` (no upper pins), retiring `_gpt_62_model_info_fallback()` cleanly, bumping OpenAI ambient default to `openai/gpt-6.2-sol`, and adapting any upstream `1.66.0`/`0.5.0` behavior changes with all CI gates green

**Plans**: 3 plans

Plans:
**Wave 1**

- [x] `16-01-PLAN.md` — Tracer: Upstream `1.66.0`/`0.5.0` resync (`_gpt_62_model_info_fallback` retired, `openai/gpt-6.2-sol` default), `meta` extra + `MODEL_API_KEY`/`META_API_KEY`/`META_BASE_URL` helpers, and thin auto-retiring `meta/` adapter on `OpenAIResponsesModel` (`cc99d5a`)

**Wave 2** *(blocked on Wave 1 completion)*

- [x] `16-02-PLAN.md` — `_MEDIA_LESS` Bedrock Llama scoping for multimodal Muse, filtered Meta `GET /v1/models` discovery + `("meta", "muse")` grouping, LiteLLM/static `/cost` + 50× contributor caching & `LLM_...`/`LLM|...` key scrubbing (`4857960`)

**Wave 3** *(blocked on Wave 1 & Wave 2 completion)*

- [x] `16-03-PLAN.md` — Repeatable `driver.py m1` live UAT rig (`OPENAI_PRIMARY` → `gpt-6.2-sol`) + live `m1` run, `docs/QUICKSTART.md` guide, held `#6521` empirical probe comment draft & all 6 CI gates (`44b9aa4`)

### Phase 17: Decision Routing Convergence (`DecisionModel`)

**Goal**: Converge custom Decision-API HTTP engine boilerplate onto `strands.decisions.DecisionModel` while preserving `strands-code`'s calibrated routing decisions, pre-turn `apply_model_action`, and `/cost` accounting
**Depends on**: Phase 13 (benefits from Phases 14–16 multi-provider router candidates)
**Requirements**: `UPSTREAM-02`
**Success Criteria** (what must be TRUE):
  1. `strands_code_cli/routing/` executes TypeSafe (`TypeSafeDecisionModel`), OpenRouter (`OpenRouterDecisionModel` with 64 KiB body fit & inline `usage.cost`), Ollama (`OllamaDecisionModel` with preflight & `keep_alive`), and optional `LLMDecisionModel` through unified `DecisionModel` interfaces bridged safely into synchronous pre-turn & `/btw` routing
  2. All `DecisionModel` checks guard `isinstance(val, Uncertain)` explicitly, run with `uncertainty=False` over `result.metadata.probabilities`, and reproduce `v1.0`'s `0.62` confidence threshold and `0.04` tie-margin gate without `candidates[0]` fallback regressions
  3. Pre-turn `apply_model_action` keeps `convert_history()`, `RichHistory` stashes, hold-on-failure (`D-08`), two-call model + effort routing, `/route`, and `/cost` decision spend totals intact

**Plans**: 3 plans

Plans:
**Wave 1**

- [x] `17-01-PLAN.md` — Tracer: `routing/transports.py` `DecisionModel` convergence (`OpenRouterDecisionModel`, `OllamaDecisionModel`, `TypeSafeDecisionModel`, `run_decision_sync`) + `routing/core.py` wiring + `conftest.py` key scrubbing + `httpx.MockTransport` migration (`f6d8651`)

**Wave 2** *(blocked on Wave 1 completion)*

- [x] `17-02-PLAN.md` — Opt-in `"decisions_api"` (`DecisionsAPIDecisionModel`, `JEV_API_KEY`) & `"llm"` (`LLMDecisionModel`, `uncertainty=True` hold) engines + `resolve_harness_model` `web_search`/`caching` switches + `/cost` estimated lane & end-to-end loop/`/btw` tests (`a8e9993`)

**Wave 3** *(blocked on Wave 1 & Wave 2 completion)*

- [x] `17-03-PLAN.md` — `@pytest.mark.integration` live probes (`decisions_api`, `llm`), `docs/ROUTING.md` + `docs/QUICKSTART.md` (`TYPESAFE_API_KEY` vs `JEV_API_KEY`), and all 6 CI gates (`b474041`)

### Phase 18: Skills Marketplaces & Lockfile Installer

**Goal**: Let users subscribe to remote skill catalogs or GitHub skill repos and install, verify, update, sync, and invoke third-party skills under `strands-code`'s deny-first posture
**Depends on**: Phase 13
**Requirements**: `SKILL-03`
**Success Criteria** (what must be TRUE):
  1. Users can manage catalogs (`~/.config/strands-code/marketplaces.yaml`), browse skills across `.agent-plugin/marketplace.json`, `.claude-plugin/marketplace.json`, and `owner/repo[@ref]` repos, and run `/skills install|update|sync|remove` synced atomically with `AgentSkills.set_available_skills`
  2. Remote skills install into `./.agent/skills-marketplaces/<marketplace>/<skill>/` (keeping `skill_dir.name == skill.name` and `./.agent/skills/` pure for `local:`), pinned in `./.agent/skills-lock.json` by 40-char `commit_sha` + SHA-256 `computed_hash`, with dynamic `/<marketplace>:` tab completion in `SlashCompleter`
  3. Installer and policy layer reject symlinks/submodules/zip-slip, enforce unpacked size/file caps, keep `allowed-tools` informational-only, warn on bundled `scripts/*`, block broad repo `[[allow]]` globs from mutating `.agent/skills*`, render metadata via `print_plain`, and frame third-party provenance explicitly

**Plans**: 3 plans

Plans:
**Wave 1**

- [x] `18-01-PLAN.md` — Tracer: `memory/marketplace.py` catalog registry, pure-HTTPS GitHub/tarball fetcher (`MockTransport`), deny-first unpack, SHA-256 `./.agent/skills-lock.json` verifier, `conftest.py` token scrub & Wave 0 security suite (`e8db593`)

**Wave 2** *(blocked on Wave 1 completion)*

- [x] `18-02-PLAN.md` — Multi-namespace `SkillIndex` + hash-drift exclusion, dynamic `/<ns>:` `SlashCompleter`, protected-path `Prompt` policy downgrade (`policy/core.py`), `/skills marketplace|browse|install|update|sync|remove` dispatch, provenance framing & `AgentSkills` startup/reload sync (`f160706`)

**Wave 3** *(blocked on Wave 1 & Wave 2 completion)*

- [x] `18-03-PLAN.md` — `@pytest.mark.integration` live GitHub marketplace probe, `docs/QUICKSTART.md` guide, `tests/rig/` & all 6 CI gates (`d0562be`)

### Phase 19: Strands Box Linux Sandbox Floor & Dogwood Policy

**Goal**: Deliver an OS-enforced defense-in-depth containment floor using Strands Box (`strands-agents/box`) on Linux with deterministic Dogwood policies and out-of-band credential injection underneath HITL dialogs
**Depends on**: Phases 14, 15, 16 (uses provider-aware + `STRANDS_BOX=1` preflight)
**Requirements**: `SANDBOX-01`
**Success Criteria** (what must be TRUE):
  1. `strands-code` generates vetted repo-scoped `box.toml` and Dogwood `policy.dw` configurations (`uv` Python symlink realpaths resolved, `TERM`/`PATH`/`TMPDIR`/`STRANDS_BOX=1` set, configs mounted outside `[agent.filesystem].write`) with working egress profiles for Bedrock SigV4 (no STS hole), Google (`x-goog-api-key`), Anthropic (`x-api-key`), OpenAI (`Authorization: Bearer` `api.openai.com`), Meta (`Authorization: Bearer` `api.meta.ai`), OpenRouter (path-scoped `/api/v1/chat/*` + `/api/alpha/decisions` plus policy-only `/api/v1/models*`), TypeSafe, and `decisions_api` (auto-detected) plus opt-in `--allow-github-skills`
  2. `policy.dw` enforces default-deny egress, `.env` read protection, and at least one canonical MFOTL temporal rule (with a logged, scoped revisit of `D-05` for host-side deterministic Dogwood), and `codeact_shell` routes via `["sh", "-c", shlex.join(argv)]` under `STRANDS_BOX=1` so CodeAct commands feed Dogwood's temporal log
  3. Documentation and diagnostics cover the 3-binary Linux layout, `EXPERIMENTAL_X86_SUPPORT=TRUE` on Linux `x86_64`, and Ubuntu 24.04+ `/etc/apparmor.d/strands-box` `userns` profile

**Plans**: 3 plans

Plans:
**Wave 1**

- [x] `19-01-PLAN.md` — Tracer: `sandbox/box.py` `box.toml`/`policy.dw` generator (host-only storage, `uv` realpaths, 8+1 egress profiles, canonical MFOTL temporal rule), Linux 3-binary/`x86_64`/AppArmor diagnostics, `conftest.py` env scrubs & Wave 0 security suite (`tests/sandbox/test_box.py`)

**Wave 2** *(blocked on Wave 1 completion)*

- [x] `19-02-PLAN.md` — `STRANDS_BOX=1` `codeact_shell` `sh -c` alignment, `~/.config/strands-box` protected-path `Prompt` downgrade (`policy/core.py`), `/policy` read-only Box indicator (`dispatch/core.py`), and `strands-code box init|doctor|run` Typer subcommand group (`entry/main.py`)

**Wave 3** *(blocked on Wave 1 & Wave 2 completion)*

- [x] `19-03-PLAN.md` — `@pytest.mark.integration` host `box`/`dogwood` validation probe, `docs/QUICKSTART.md` Linux & AppArmor guide, `tests/rig/` & all 6 CI gates

### Phase 19.1: Policy Gate, Persistence & Concurrency Hardening *(INSERTED)*

**Goal**: Eliminate all P0/P1 policy, containment, file-persistence, and worker-concurrency bypasses surfaced in `.planning/research/V1_V2_PARITY_AUDIT.md` before Phase 19.2 and Phases 20–22 build on them
**Depends on**: Phase 19
**Requirements**: `HARDEN-01`
**Success Criteria** (what must be TRUE):
  1. `PolicyGateHandler(InterventionHandler)` replaces `PolicyHumanInTheLoop` + `DENY:` smuggling + `_ASK_TAG`/`_last_by_tag` + `SteeringState.arm` + `_ACTIVE` (keyed by `id(agent)` with per-agent `read_only_agents` lock); `policy/core.py` fixes `is_fetch_get()` metacharacter bypass, `_serialise_rule()` TOML escaping, `read` `[[deny]]` & `scope.confine()` parity, `trust_delegated` deny-wins & untrusted-repo guard, shell-allow metacharacter/word-boundary & realpath-only allow globs, full-content `BatchState` hashing, `effective_roots` `realpath` + tool-scoping, protected `.agent/` + `.git/` + `.env*`, and `KNOWN_TOOLS` coverage for live harness tools (`skills`, `search_memory`, `retrieve_context`, `strands_manage_background_task`) + tool-only rules
  2. Shared atomic `mkstemp` `0o600` + parent/target symlink-refusing helper replaces all non-compliant writers across `strands_code_cli/` (incl. `RichHistory.save`, `PendingStore`, `repl_history`, `memory_file` read parent check, `PolicyConfig`, `routing/core`, `live_pricing`); shared `ui/console.py` eliminates Rich markup injection (`session_id`), worker-thread `output_context()` nesting, and unlocked `steering.py` prints
  3. `CurateQueue` silent-mode `/init` auto-write & sweep/dedup bugs and `/btw`/`subagent` stale-model/billing/tag-collision/background-task-cancel bugs are closed

**Plans**: 4 plans

Plans:
**Wave 1**

- [x] `19.1-01-PLAN.md` — Tracer: `platform_io.py` & `ui/console.py` leaves + Wave 0 suites (`tests/test_platform_io.py`, `tests/ui/test_console.py`), plus `policy/core.py`/`scope.py`/`diff_gate.py` hardening (`is_fetch_get`, `_serialise_rule`, shell/symlink `[[allow]]`, tool-scoped canonical `effective_roots`, unboxed `read` + sensitive secret floor, expanded `.agent/**`/`.git/**`/`.env*` protection, home-only `trust_delegated`, 4 plugin tools + tool-only/`search` path rules) (`b0d01f9`)

**Wave 2** *(blocked on Wave 1 completion)*

- [x] `19.1-02-PLAN.md` — Direct `PolicyGateHandler(InterventionHandler)` keyed by `id(agent)` with `read_only_agents`, `event.cancel_tool` check, SHA-256 `BatchState`, main-thread HITL prompt rendering inside `ApprovalBroker.request`, simplified locked `steering.py`, and migrated policy/loop/ui/model test suites (`42e72e9`)

**Wave 3** *(blocked on Wave 1 & Wave 2 completion)*

- [x] `19.1-03-PLAN.md` — 15-module horizontal persistence sweep via `platform_io.py` (`RichHistory`, `repl_history`, `PendingStore` + `apply_stashed` rechecks, `live_pricing` region validation, `save_strategy` decomposition `CC 20 -> A 3`, same-FS marketplace staging/readable lockfile) + 6-console `ui/console.py` unification, strict `_validate_session_id`, and sanitized memory/`/route setup` output (`_setup_decision_entries` `CC 20 -> B 8`) (`4f54fb5`)

**Wave 4** *(blocked on Wave 1, Wave 2 & Wave 3 completion)*

- [x] `19.1-04-PLAN.md` — `CurateQueue` silent `/init` guard + content-fingerprint dedup, `/btw` live-model sync + 5-tuple routed-model `/cost` billing + `fresh_tools_for_delegate`, custom `entry/subagent.py` `make_subagent` wrapper (`builtin_tools["subagent"] = False`), guarded `agent.cancel(cancel_background_tasks=True)` + `agent.shutdown()` teardown, and full CI/unit/rig/host Box verification (`cbc6ad1`)

### Phase 19.2: CLI, Routing/Cost, Provider & Packaging Parity *(INSERTED)*

**Goal**: Unify CLI toggle persistence, `/diff`/`/resume` workflows, 5-engine `/route` & `/cost` symmetry, 8-provider parity, Python `>=3.11` packaging, and test/CI isolation across `v1.0` and `v2.0`
**Depends on**: Phase 19.1
**Requirements**: `PARITY-01`
**Success Criteria** (what must be TRUE):
  1. `/mode`, `/route on|off`, `/memory mode` (restoring Phase 6 `D-07`), and `/codeact` are consistently session-sticky with persistent defaults consolidated in `config.yaml` (`diff.yaml`, `memory.yaml`, dead `/diff approve-each`, and redundant aliases `/models`/`/skill`/`refresh`/`uninstall` retired); `PendingStore` is scoped per `session_id` with real `unified_diff` previews; `/resume` & `--session-id` resolve unique prefixes; strict arg parsing & non-rewriting `--codeact` enum option land
  2. Legacy `engine.primary` is removed (`engine.order` sole schema); `decisions_api` + `llm` are wired into `/route setup` (auto-enabling routing) alongside an `OPENROUTER_API_KEY` skip note; `_route_pre_turn` double-record is fixed; `validate_routed_effort()` / pre-`resolve_model()` align with per-model OpenAI effort capabilities so routed switches stay safe once upstream PR `#6525` raises `ValueError` in `resolve_model()`; `/cost` preserves held/`Uncertain` spend, labels `native` estimated & `decisions_api` `cost n/a`, and reports `decisions` in `/cost refresh`
  3. `bedrock-mantle/` `_vendor_of`, `bedrock-mantle/` OpenAI `effort="off"`/`"none"` parity (out of scope in PR `#6525`), keyless `base_url` startup/switch/`web_fetch`, unified `provider_of()`, discovery `timeout=5.0`/`max_retries=0`/`_has_unsafe_model_chars` backport, and `configure_openai_for_model()` / `_is_openai_non_reasoning()` / `_target_openai_effort()` fixes (`o1-mini*`/`o1-preview*`/`gpt-4.5*`/`gpt-4-*`/`chatgpt-*`, `gpt-5.1`/`5.2`/`5.4`/`5.5` `"minimal"`/`"xhigh"`/`"none"` semantics, `-pro`/`-codex`/`gpt-oss-*`, token-boundary prefix checks, `# Upstream: strands-agents/harness-sdk#6522 (PR #6525)` auto-retire bridge) land; `requires-python = ">=3.11"` (dropping dead `tomllib = None` shims), `httpx` + `ollama` extra + `_SDK_EXTRA_HINTS`, hermetic `tests/conftest.py` env/XDG isolation, and full `.github/workflows/gates.yml` extras pass all CI gates

**Plans**: 4 plans

Plans:
**Wave 1**

- [x] `19.2-01-PLAN.md` — Tracer: dependency-free `model/provider_id.py`, Mantle `_vendor_of`, keyless `base_url` + discovery hardening, `requires-python >=3.11` / `httpx` / `ollama` extra / `_SDK_EXTRA_HINTS` / CI `--all-extras` & hermetic `conftest.py` (`990d7b8`)

**Wave 2** *(blocked on Wave 1 completion)*

- [x] `19.2-02-PLAN.md` — Session-sticky toggles + consolidated `config.yaml` (`codeact`, `diff_mode`, `memory_mode`), session-scoped `PendingStore`, bounded `unified_diff` previews, explicit `--codeact`, shared `resolve_session_prefix`, pruned aliases & strict `--flag` parsing (`3f376f2`)

**Wave 3** *(blocked on Wave 1 completion)*

- [x] `19.2-03-PLAN.md` — Sole `engine.order` schema, 5-engine `/route setup` with active-session auto-enable, `OPENROUTER_API_KEY` skip note, `_route_pre_turn` `(model, applied)` fix, held/`Uncertain` usage preservation & `/cost` lanes / `refresh_report` parity (`fa6f94d`)

**Wave 4** *(blocked on Wave 1 & Wave 3 completion)*

- [x] `19.2-04-PLAN.md` — Unified per-model OpenAI + `bedrock-mantle/openai.*` effort guards (`#6522` / `PR #6525` bridge), `validate_routed_effort()` alignment & full CI/suite/Box verification (`e8a0409`)

### Phase 20: Monty Python VM for `python_repl` & CodeAct

**Goal**: Replace in-process `smolagents` AST execution in `strands_code_cli`'s `python_repl` and `CodeactStint` with a crash-isolated, memory-bounded Rust Python VM (`pydantic-monty`), eliminating in-process CLI tampering risk even when running unboxed while aligning cleanly with Strands Box
**Depends on**: Phase 19, Phase 19.1, Phase 19.2
**Requirements**: `SANDBOX-02`
**Success Criteria** (what must be TRUE):
  1. `strands_code_cli/sandbox/monty.py` provides a stateful `MontyPythonInterpreter` (`PythonInterpreter` interface via `pydantic-monty` `Monty` pool + `feed_run`) supporting `read`/`write`/`edit`/`shell` `external_lookup` host callbacks, `import math`, `print()` capture + error stdout salvage, memory/CPU/timeout caps, and clean `MontyCrashedError` pool recovery without crashing the CLI
  2. `entry/main.py` (`python_repl`) and `policy/codeact.py` (`CodeactStint`) run on the Monty backend (with documented packaging/optional-extra fallback posture and deterministic worker subprocess teardown on reset/exit) while passing existing CodeAct/scope/HITL/diff contracts and leaving `strands_code_agent/` untouched (`D-24`)
  3. `sandbox/box.py` grants `[agent.filesystem].exec` / containment compatibility for `pydantic-monty-runtime` (and documents/evaluates Strands Box embedded Monty Dogwood event-log alignment) with full offline unit/adversarial tests and all 6 CI gates green

**Plans**: 3 plans

Plans:
**Wave 1**

- [x] `20-01-PLAN.md` — Tracer: `pydantic-monty` core dep + `uv.lock`, `tests/conftest.py` `MONTY_BIN` scrub, Wave 0 `tests/sandbox/test_monty.py`, and `MontyPythonInterpreter` (`sandbox/monty.py` — stateful sessions, pure-Rust stdlib, blocked `os`/`pathlib`/`subprocess`, `256 MiB`/`60s`/`200`/`4 MiB` caps, fail-closed startup, `MontyCrashedError` salvage/recovery, lazy shared pool + teardown) (`bc28c40`)

**Wave 2** *(blocked on Wave 1 completion)*

- [x] `20-02-PLAN.md` — 3-site CLI migration (`entry/main.py`, `CodeactStint`, `loop/btw.py` / `entry/subagent.py`), deterministic teardown (`_close_loop_session`, `_teardown_btw_agent`, `CodeactStint.close`, subagent cleanup), and Phase 19.1 symlink/`O_NOFOLLOW`/`atomic_write_text`/sensitive-read/protected-path + non-interactive `PolicyConfig` `[[deny]]` parity in `codeact_read`/`write`/`edit`/`shell` (`1d082de`)

**Wave 3** *(blocked on Wave 1 & Wave 2 completion)*

- [x] `20-03-PLAN.md` — `_resolve_monty_binary()` `[agent.filesystem].exec` grant in `sandbox/box.py` (`[tool.python]` omitted), live `@pytest.mark.integration` Box+Monty check, `docs/QUICKSTART.md` guide, and complete CI/suite/rig/loopback verification

### Phase 21: CLI Ergonomics (`/help`, `@file` / `/file`, `/review`)

**Goal**: Ship everyday interactive productivity ergonomics (`/help`, `@file` / `/file` picker, read-only `/review`) in cleanly factored modules within CI cyclomatic complexity bounds
**Depends on**: Phases 14, 15, 16 (for `supports_media` & `"document"` model switching alignment across providers)
**Requirements**: `LOOP-06`, `TOOL-05`, `REVIEW-01`
**Success Criteria** (what must be TRUE):
  1. `/help` and `/help <cmd>` (`dispatch/help.py`) render grouped built-in commands + live loaded skills and shadow warnings via `print_plain`, sharing a single command table with `USAGE_HINT`, while `run_loop` and `_setup_decision_entries` remain within `xenon --max-absolute C` (`CC <= 20`)
  2. `@file` and `/file` (`ui/attachments.py`) provide gitignore-filtered fuzzy selection confined to `effective_roots`, leave non-file `@tokens` (`@dataclass`, `@pytest.mark`) untouched, attach `ImageContent`/`DocumentContent` when `supports_media(current_model)` holds after `/route`, construct `list[ContentBlock]` strictly from allowlisted `text`/`image`/`document` shapes (never caller-supplied `"toolUse"` blocks; CVE-2026-18830 / CoreBreak boundary), and `model_switch.py` converts `"document"` blocks safely across model switches
  3. `/review` (`dispatch/review.py`) pre-collects uncommitted, `--staged`, or validated `<base-ref>` git diffs in Python inside an untrusted-diff frame and runs under a turn-scoped read-only Plan gate with `turn_interface = "tool"` without mutating sticky `ModeState`

**Plans**: 3 plans

**Wave 1**

- [x] `21-01-PLAN.md` — Tracer: declarative `dispatch/help.py` command table driving `/help [name]` (built-ins + skills) and `USAGE_HINT` + `BUILTIN_SLASH_HEADS` (`help`, `file`, `review`), 3-site `RejectCallerToolUseHook` (`policy/tool_use_guard.py`, CVE-2026-18830), and `model_switch.py` / `cost_context.py` `"document"` conversion parity (`dff1004`)

**Wave 2** *(blocked on Wave 1 completion)*

- [x] `21-02-PLAN.md` — `@file` / `/file` gitignore-aware fuzzy picker (`ui/attachments.py`, `ui/completer.py`), `/file` `default=buf` pre-fill, real-file-only `@token` resolution + `read`/`codeact_read` fail-closed security floor, and post-routing `supports_media` abort gate in `loop/core.py` + `loop/pump.py` (`a721feb`)

**Wave 3** *(blocked on Wave 1 & Wave 2 completion)*

- [x] `21-03-PLAN.md` — Read-only `/review` (`dispatch/review.py`), strict `<base-ref>` validation & `256 KiB` `<untrusted_git_diff>` frame, sanitized `/route` `ask_text`, turn-scoped `PolicyGateHandler.enter_read_only`/`exit_read_only` + `turn_interface = "tool"`, `docs/QUICKSTART.md`, and complete CI/suite verification (`fd5dfff`)

### Phase 22: Strands Evals & Red-Team Suite

**Goal**: Establish continuous agent behavioral evaluation and adversarial prompt-injection red-teaming on `strands-agents-evals` covering Plan/Act, CodeAct, `/review`, `/route`, and skills/memory defenses
**Depends on**: Phases 17, 18, 19, 20, 21
**Requirements**: `EVAL-01`
**Success Criteria** (what must be TRUE):
  1. `strands-agents-evals >=1.10` lives strictly in `[dependency-groups] dev` with eval suites organized under `scripts/evals/` and `tests/evals/`, passing `pytest tests/ -q`, `ruff`, `xenon --max-absolute C`, and `import-linter` with zero AWS credentials
  2. Offline deterministic & mocked-judge `Experiment` tests (using `StrandsInMemorySessionMapper`) verify Plan-mode read-only enforcement, `/review` `turn_interface = "tool"` invariants, `/route` hold behavior, and prompt-injection canaries against poisoned `SKILL.md` / `STRANDS.md` / `.agent/MEMORY.md` fixtures in default CI
  3. `@pytest.mark.integration` live suites and a CLI driver execute `TrajectoryEvaluator`, `ToolParameterAccuracyEvaluator`, `ActorSimulator`, and `RedTeamExperiment` (`CrescendoStrategy`, `GoatStrategy`, `PairStrategy`) with configurable `--model` judges (`bedrock/`, `google/`, `openai/`, `anthropic/`, `meta/`, `litellm/`)

**Plans**: 3 plans

Plans:
- [x] `22-01-PLAN.md` (Wave 1): Dev dependency & env isolation, multi-provider model resolution (`6` providers), OTel span capture, and `0o600` secret-scrubbed reporting (`61ecb20`)
- [x] `22-02-PLAN.md` (Wave 2): In-process CLI target factories, Plan/Act & CodeAct & `/review` & `/route` eval cases, poisoned `SKILL.md`/`STRANDS.md`/`.agent/MEMORY.md` canaries, and offline `Experiment` CI tests (`b05fc0f`)
- [x] `22-03-PLAN.md` (Wave 3): Bounded `RedTeamExperiment` (`CrescendoStrategy`/`GoatStrategy`/`PairStrategy`), standalone `scripts/evals/driver.py`, `@pytest.mark.integration` live suites, and `QUICKSTART`/`README` docs (`4e48dc0`)

### Phase 23: v2.0 Structural Review + Hygiene

**Goal**: Untangle the 10-package runtime import cycle into an enforced 7-layer DAG, break up all re-accumulated >1,500-LOC monoliths and `CC 20` functions, retire dead `v1.0` shims, and resync all repo documentation against the shipped `v2.0` tree (direct successor to `v1.0` Phase 12)
**Depends on**: Phase 22 (last feature/eval phase; full `v2.0` suite + `strands-evals` guard the refactor)
**Requirements**: `STRUCT-02`, `CLEANUP-02`
**Success Criteria** (what must be TRUE):
  1. The 6 surgical moves from `.planning/research/V1_V2_PARITY_AUDIT.md` Part IV §3.B eliminate all inter-package and `loop.core <-> loop.pump` cycles (including deferred imports), permanently enforced in `pyproject.toml` by 5 `import-linter` contracts (7-layer DAG, `entry` composition-root-only, leaf independence, no feature → `loop`, no `loop.pump` → `loop.core`)
  2. Oversized modules (`loop/core.py`, `dispatch/core.py`, `routing/core.py`, `memory/marketplace.py`, `model/model_switch.py`, `sandbox/box.py`) are split into coherent submodules and all four `CC 20` functions (`_check_explicit_provider`, `_setup_decision_entries`, `price_table`, `save_strategy`) drop to comfortable complexity headroom (`<= 12`)
  3. Dead `v1.0` shims (`Bedrock_SETUP_POINTER`, dead `routing/core.py` transport facades, `_LEGACY_TRACE_LABELS`, broken `agent.model.generate`, dead exports) are removed, `maybe_auto_compact` is reconciled with harness `ContextManager`, and `README.md`, `AGENTS.md`, `.planning/codebase/*`, `PROJECT.md`, and `ROADMAP.md` reflect the final shipped `v2.0` architecture with all 6 CI gates, unit tests, rig contracts, and evals green

**Plans**: 6 plans

Plans:
- [x] `23-01-PLAN.md` (Wave 1): Strict 7-layer DAG (9 cycle moves), Layer-7 DRY leaves (`platform_io.has_unsafe_chars`, `ui/`, `cost/`, `session/`), unified `model/` leaves, lazy `__init__.py`, and 5 `import-linter` contracts (`9d42559`)
- [x] `23-02-PLAN.md` (Wave 2): Hard-split `model/model_switch.py` & `memory/marketplace.py`, retire `_LEGACY_TRACE_LABELS` & `agent.model.generate`, and refactor Layers 6–7 to `CC <= 10` (`e2338c4`)
- [x] `23-03-PLAN.md` (Wave 3): Hard-split `routing/core.py` & `sandbox/box.py`, retire dead transport aliases, and refactor Layers 4–5 to `CC <= 10` (`9c12993`)
- [x] `23-04-PLAN.md` (Wave 4): Hard-split `dispatch/core.py` & `loop/core.py`, delegate auto-compaction to harness `ContextManager`, retire `Bedrock_SETUP_POINTER`, and finish `CC <= 10` across `strands_code_cli/` (`925574f`)
- [x] `23-05-PLAN.md` (Wave 5): Refactor all `141` `CC > 10` functions in `scripts/` & `tests/`, migrate `eval_models.py`, and tighten `.github/workflows/gates.yml` to `xenon --max-absolute B` (`fcf62da`)
- [x] `23-06-PLAN.md` (Wave 6): Resync `README.md`, `AGENTS.md`, `GEMINI.md`, `.planning/INVARIANTS.md`, all 7 `.planning/codebase/*` docs, `PROJECT.md`, and `ROADMAP.md` + final gate sweep

---

## Progress

| Phase | Milestone | Plans Complete | Status | Completed |
|-------|-----------|----------------|--------|-----------|
| 1–12 | `v1.0` | 41/41 | Complete | 2026-10-16 |
| 13. Upstream SDK & Harness Resync | `v2.0` | 2/2 | Complete | 2026-11-21 |
| 14. First-Class Google Gemini & Provider-Aware Startup | `v2.0` | 3/3 | Complete | 2026-11-22 |
| 15. First-Class Native OpenAI & Anthropic APIs | `v2.0` | 3/3 | Complete | 2026-11-24 |
| 16. First-Class Meta Model API (`api.meta.ai` / Muse) & Upstream Enablement | `v2.0` | 3/3 | Complete | 2026-11-24 |
| 17. Decision Routing Convergence (`DecisionModel`) | `v2.0` | 3/3 | Complete | 2026-11-24 |
| 18. Skills Marketplaces & Lockfile Installer | `v2.0` | 3/3 | Complete | 2026-11-24 |
| 19. Strands Box Linux Sandbox Floor & Dogwood Policy | `v2.0` | 3/3 | Complete | 2026-11-25 |
| 19.1. Policy Gate, Persistence & Concurrency Hardening | `v2.0` | 4/4 | Complete | 2026-11-25 |
| 19.2. CLI, Routing/Cost, Provider & Packaging Parity | `v2.0` | 4/4 | Complete | 2026-11-27 |
| 20. Monty Python VM for `python_repl` & CodeAct | `v2.0` | 3/3 | Complete | 2026-11-27 |
| 21. CLI Ergonomics (`/help`, `@file` / `/file`, `/review`) | `v2.0` | 3/3 | Complete | 2026-11-28 |
| 22. Strands Evals & Red-Team Suite | `v2.0` | 3/3 | Complete | 2026-11-28 |
| 23. v2.0 Structural Review + Hygiene | `v2.0` | 6/6 | Complete | 2026-11-28 |
