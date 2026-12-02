# Milestones

## v2.1 — Stabilization & Smart Routing

- **Status:** Shipped 2026-12-01 · Archived 2026-12-01
- **Git tag:** `v2.1`
- **Git range:** `0dd86ab..0f11649` (77 commits since `v2.0`; 170 files changed, `+22,219` / `-1,733` lines)
- **Scope:** 7 phases (`24`–`29`, incl. inserted `25.1`), 18 plans, 42 tasks, 90,086 Python LOC (`strands_code_cli` `31,835` · `tests` `54,060` · `scripts` `4,191`), 2,403 default tests (+20 `@pytest.mark.integration`), `5/5` `import-linter` contracts, `xenon --max-absolute B` (`CC <= 10`)
- **Timeline:** 2026-11-28 → 2026-12-01
- **Audit:** `PASSED` (`22/22` requirements, `7/7` phases, `45/45` verification criteria, `30/30` UAT checks, `56/56` security threats closed / `0` open, `7/7` Nyquist validated, `6/6` E2E flows)
- **Archives:**
  - [v2.1 Roadmap](milestones/v2.1-ROADMAP.md)
  - [v2.1 Requirements](milestones/v2.1-REQUIREMENTS.md)
  - [v2.1 Milestone Audit](milestones/v2.1-MILESTONE-AUDIT.md)
  - [v2.1 Phases (24–29 + 25.1)](milestones/v2.1-phases/)

### Key Accomplishments

1. **Policy, Shell-Deny & Symlink Boundary Hardening (Phase 24):** Closed exact-file allow rule parent-tree widening (`_rule_base_dir` & `effective_roots()`), replaced the `git fetch` denylist with a strict read-only safe-flag/positional allowlist, unified glued `env -S<payload>` + POSIX assignment unwrapping across `codeact_shell` and `shell` `[[deny]]` rules, and fixed symlink-boundary traversal in `refuse_symlink_under_roots`, `@file` attachments, and `scan_repo()`.
2. **REPL Concurrency, `/btw`, Memory Revise, Cost & `SessionIndex` Stabilization (Phase 25):** Eliminated sibling/depth-2 subagent Monty teardown races, `/btw`-subagent Ctrl-C deadlocks, `_close_loop_session` shutdown hangs, memory `revise` seed/queue drift, failed Plan-mode arming, raw `bytes` token inflation, Bedrock Converse compaction alternation breaks, non-numeric pricing sentinel crashes, nested `toolResult` / forked history media conversion gaps, and multi-terminal `SessionIndex` write races (`fcntl.flock`).
3. **Lockstep Strands Ecosystem Upgrade & Dependency Consolidation (Phase 25.1):** Upgraded to `strands-agents >=1.68.0`, `strands-harness >=0.6.0`, and `strands-agents-evals >=1.13.2` (adapting `#6088` vended subagents, `#6509` graduated `ContextManager`, `#6528` `manage_background_task`, and `#6608` `providerData` provenance), consolidated Dependabot PRs `#23`–`#26` (`pyyaml 6.0.4`, `pandas 3.1.2`, `import-linter 2.17`, `openai 3.61.0`), and documented the `strands-harness` `pydantic-monty==0.0.23` pin.
4. **Strands Box, Marketplace & Slash-Dispatch Hardening (Phase 26):** Emitted dynamic `LITELLM_API_KEY` egress refs for `openrouter` in `box init`, exposed cross-repo CLI virtualenvs read-only in `[agent.filesystem].read`/`exec`/`PATH`, fixed writable `ws/.venv/bin` `PATH` fallback, enabled slash-containing GitHub `@ref` specs, hardened containment-verified local `SkillIndex.remove()`, aligned symlink drift recovery messages, and made slash command `ValueError`s fail soft across `dispatch/` and `loop/`.
5. **Routing Setup, Same-Model Effort & Provider Endpoint Alignment (Phase 27):** Fixed live same-model routed effort switching (`apply_switch` without history conversion churn across main turns and `/btw`), `/route setup` `litellm/openrouter/` prefixing and auto-derived `levels`, strict `/route validate` & strategy deduplication, keyless `_openrouter_attempt` diagnostics, and unified `litellm/` gateway keys + `OPENAI_BASE_URL` `api_mode: chat` across all 5 active call sites + custom discovery.
6. **Declarative Capabilities & Smart vSR Routing Intelligence (Phases 28–29):** Consolidated per-family effort specs (closing the Meta effort bypass), split image vs document modality flags, and `MODEL_LIMITS` into `model/model_capabilities.py`; added zero-file-read `inspect_turn_attachments()` + deterministic 80% context & modality pre-filtering; shipped SAAR warm prefix-cache economics (`<= 300s` & `>= 4,096` tokens) with hysteresis & `_MARGIN_EPS`; added privacy-safe non-history `prev_*` escalation signals; and collapsed model+effort selection into a single 1-RTT decision call across all 5 `DecisionModel` engines.

---

## v2.0 — Ecosystem Alignment, Marketplaces, Sandbox & Evals

- **Status:** Shipped 2026-11-28 · Archived 2026-11-28
- **Git tag:** `v2.0`
- **Git range:** `6197d2c..b941381` (213 commits since `v1.0`; 599 files changed, `+72,879` / `-15,583` lines)
- **Scope:** 13 phases (`13`–`23`, incl. inserted `19.1` & `19.2`), 43 plans, 89 tasks, 79,767 Python LOC (`strands_code_cli` `29,177` · `tests` `46,402` · `scripts` `4,188`), 2,189 default tests (+20 `@pytest.mark.integration`), `5/5` `import-linter` contracts, `xenon --max-absolute B` (`CC <= 10`)
- **Timeline:** 2026-11-21 → 2026-11-28
- **Audit:** `PASSED` (`17/17` requirements, `13/13` phases, `128/128` verification criteria, `74/74` UAT checks, `0` open security threats, `13/13` Nyquist validated, `6/6` E2E flows)
- **Archives:**
  - [v2.0 Roadmap](milestones/v2.0-ROADMAP.md)
  - [v2.0 Requirements](milestones/v2.0-REQUIREMENTS.md)
  - [v2.0 Milestone Audit](milestones/v2.0-MILESTONE-AUDIT.md)
  - [v2.0 Phases (13–23)](milestones/v2.0-phases/)

### Key Accomplishments

1. **Upstream SDK/Harness Resync & 8-Provider Native APIs (Phases 13–16):** Re-based onto `strands-agents >=1.66.0` & `strands-harness >=0.5.0`, shipped first-class `google/` Gemini, native `openai/` (Responses API), native `anthropic/` (Messages API), and `meta/` (`api.meta.ai` / Muse) with zero-AWS preflight, cache-aware `/cost`, live `/model` discovery, and upstream harness issues (`#6510`, `#6521`, `#6522`).
2. **Decision Routing Convergence & Deny-First Skills Marketplaces (Phases 17–18):** Converged all 5 routing engines onto `strands.decisions.DecisionModel` (adding `decisions_api` and `llm` alongside OpenRouter, Ollama, and TypeSafe), and shipped pure-HTTPS remote skills marketplaces with SHA-256 `./.agent/skills-lock.json` pinning and dynamic `/<ns>:` tab completion.
3. **Defense-in-Depth Sandbox Floor & Policy/Parity Hardening (Phases 19, 19.1, 19.2, 20):** Delivered Strands Box (`v0.3.1+`) Linux `box.toml` + Dogwood `policy.dw` containment, replaced in-process `smolagents` in `strands_code_cli` with the crash-isolated `pydantic-monty` Rust Python VM, migrated to direct `PolicyGateHandler(InterventionHandler)`, unified `platform_io.py` `0o600` symlink-safe persistence, and consolidated session-sticky CLI toggles onto `config.yaml` (`requires-python >=3.11`).
4. **Interactive Ergonomics & Safe Multimodal Attachments (Phase 21):** Shipped declarative `/help`, gitignore-confined `@file` / `/file` attachments with `"document"` model-switch conversion and 3-site `RejectCallerToolUseHook` (CVE-2026-18830), and read-only `/review` with `<untrusted_git_diff>` framing.
5. **Automated Evals & Red-Team Suite (Phase 22):** Built offline deterministic/canary `Experiment` CI suites plus bounded live `ActorSimulator` and `RedTeamExperiment` (`Crescendo`/`GOAT`/`PAIR`) tooling on `strands-agents-evals >=1.10`.
6. **Strict 7-Layer DAG & Repo-Wide Hygiene (Phase 23):** Untangled all runtime cycles into 5 `import-linter` contracts (`0` module/package cycles), hard-split all 6 >1,500-LOC monoliths with zero re-export facades, tightened CI to `xenon --max-absolute B` (`CC <= 10`), reconciled auto-compaction onto harness `ContextManager`, consolidated `D-09` DRY leaves, and resynced all repo docs & `.planning/codebase/*` maps.

---

## v1.0 — Conversational Coding CLI

- **Status:** Shipped 2026-10-16 · Archived 2026-11-21
- **Git tag:** `v1.0`
- **Git range:** `4a23ae2..faecd77` (517 commits above `upstream/main`; 370 files changed, `+90,802` / `-1,162` lines)
- **Scope:** 12 phases, 41 plans, 129 tasks, 40,840 Python LOC across `strands_code_cli`, `tests`, and `scripts`, 1,549 automated tests
- **Timeline:** 2026-09-22 → 2026-10-16 (initial build retrospective: `docs/initial_build/RETROSPECTIVE.md`, $25.39 total build spend across 2.27B tokens at 91.6% prompt-cache hit rate)
- **Archives:**
  - [v1.0 Roadmap](milestones/v1.0-ROADMAP.md)
  - [v1.0 Requirements](milestones/v1.0-REQUIREMENTS.md)
  - [v1.0 Phases (01–12)](milestones/v1.0-phases/)

### Key Accomplishments

1. **Resumable Coding REPL & Diff-Gated Tooling (Phases 1–2):** File-local `./.agent/sessions` (`--session-id`, `/resume`, `/rename`, `/forget`), grep-first `/search`, and diff-gated `write`/`edit` with `/diff` review.
2. **Deny-First Approval Gate, Plan/Act & Anytime Steering (Phases 3–4):** Main-thread `ApprovalBroker` with standing TOML `/policy` rules, session-sticky Plan → `/approve` → Act (`/mode`), tool-boundary steering, and clean Ctrl-C turn cancellation.
3. **Multi-Provider `/model`, `/cost` Actuals+Estimates & Context Controls (Phases 5 & 10):** Idle-safe `/model` switching with `[Thinking trace]` history conversion, OpenRouter actuals + catalog estimates in `/cost`, and pair-atomic `/compact`, `/clear`, `/context` (80% auto-compact).
4. **Local Skills & Curated Dual-File Memory (Phase 6):** Live-reloadable `./.agent/skills` slash invocation (`/skills`) plus dual `STRANDS.md` + `.agent/MEMORY.md` auto-load with `/init` drafting and `/memory` NL curate/revise loops.
5. **Parallel `/btw` Side Channel & Calibrated Decision Routing (Phases 7–9):** Concurrent `/btw` subagent answers under shared `[main]`/`[btw]` approvals, plus per-ask model + effort routing (`/route`) across OpenRouter, Ollama, and Native TypeSafe Jev (`0.62`/`0.04` probe-calibrated gate).
6. **Opt-In CodeAct & Gated 10-Package Architecture (Phases 11–12):** `--codeact` / `/codeact` (`tool|code|both`) with whole-block syntax approvals, backed by a 10-package breakup enforced in CI by `ruff`, `xenon --max-absolute C`, `import-linter`, and 1,549 tests.
