# Milestones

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
