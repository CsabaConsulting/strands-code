---
gsd_state_version: "1.0"
milestone: v2.1
current_phase: "28"
current_phase_name: "Declarative Capabilities & Hard Pre-Filtering (vSR #5 & #1)"
current_plan: 3
status: verified
stopped_at: Phase 28 UAT complete (5/5 passed at a357699; UAT fixes 490534b & a357699)
last_updated: "2026-12-02T04:44:00Z"
last_activity: 2026-12-01
last_activity_desc: Completed Phase 28 UAT (5/5 passed; UAT fixes 490534b & a357699; 2,352 tests passing)
state_head: a357699
progress:
  total_phases: 7
  completed_phases: 6
  total_plans: 15
  completed_plans: 15
---

# Project State

## Project Reference

See: [.planning/PROJECT.md](PROJECT.md) (updated 2026-11-28)

**Core value:** A single ask — spec it, build it, test it, open the PR — completes end to end without the user leaving the conversation.
**Current focus:** Phase 28 UAT complete (`5/5` passed at `a357699`, `2,352` tests green) — ready for `/gsd-secure-phase 28`, `/gsd-validate-phase 28`, or `/gsd-discuss-phase 29`

## Current Position

Milestone: `v2.1` (Stabilization & Smart Routing) — Active (`Phases 24–29 + 25.1`, `22` requirements)
Phase: 28 (Declarative Capabilities & Hard Pre-Filtering (vSR #5 & #1)) — UAT Complete
Plan: 3 of 3 in Phase 28
Status: Verified & UAT Complete (`28-VERIFICATION.md` PASSED, `28-UAT.md` `5/5` passed)
Last activity: 2026-12-01 — Completed Phase 28 UAT (`5/5` passed; UAT fixes `490534b` & `a357699`, `2,352` tests passing)

Progress: [█████████░] 86%

## Performance Metrics

- `v1.0` shipped 2026-10-16: 12 phases, 41 plans, 129 tasks ([v1.0 Archive](MILESTONES.md))
- `v2.0` shipped 2026-11-28: 13 phases, 43 plans, 89 tasks, `17/17` requirements, `2,189` default tests ([v2.0 Archive](MILESTONES.md))

## Accumulated Context

### Decisions

All `v1.0` and `v2.0` key decisions are archived in [.planning/PROJECT.md](PROJECT.md) and [.planning/MILESTONES.md](MILESTONES.md).
- **Phase 24 (`D-01`..`D-04`):** Closed all 6 policy, security, and symlink-boundary findings (`SEC-01`..`SEC-04`) across `policy/scope.py`, `policy/core.py`, `policy/codeact.py`, `platform_io.py`, `dispatch/attachments.py`, and `memory/memory_file.py`; archived `2026-11-29-fix-policy-security-bugs.md`.
- **Phase 25 (`D-01`..`D-05`):** Closed all 16 loop, subagent, `/btw`, memory revise, cost/compaction/pricing, history conversion, and `SessionIndex` findings (`LOOP-07`, `LOOP-08`, `COST-03`, `HIST-01`, `SESS-02`); archived `2026-11-29-fix-loop-history-and-cost-bugs.md`.
- **Phase 25.1 (`D-01`..`D-05`):** Lockstep `strands-agents >=1.68.0` / `strands-harness >=0.6.0` / `strands-agents-evals >=1.13.2` + Dependabot `#23`–`#26` (including `openai 3.51.0`), strict `"manage_background_task"` rename (`#6528`), defense-in-depth signature stripping + `providerData` preservation (`#6608`), and keep `pydantic-monty==0.0.23` via upstream harness pin.
- **Phase 26 (`D-01`..`D-05`):** Closed all 8 sandbox `box init`, skills marketplace/registry, and slash-dispatch findings (`SANDBOX-03`, `SKILL-05`, `DISP-01`) across `sandbox/{providers,render}.py`, `memory/{_github,skills,_lock}.py`, `dispatch/{skills_cmd,memory_cmd}.py`, `loop/{memory_review,core}.py`, and `docs/QUICKSTART.md` + `strands-agents/box v0.3.3` compatibility verification; archived `2026-11-29-fix-sandbox-skills-and-dispatch-bugs.md`.
- **Phase 27 (`D-01`..`D-05`):** Closed all 11 routing setup, same-model effort, and provider endpoint findings (`ROUTE-04`, `ROUTE-05`, `MODEL-10`) across `routing/{core,strategy,validate}.py`, `loop/{routing_hook,core,subagent}.py`, `dispatch/{route_setup,model_picker}.py`, `model/{credentials,resolve,provider_id,model_capabilities,discovery}.py`, `entry/{main,first_run}.py`, and `docs/{ROUTING,QUICKSTART}.md`; archived both Phase 27 todos (`27-VERIFICATION.md` PASSED).
- **Phase 28 (`D-01`..`D-05`):** Locked single declarative capability table + `model-capabilities.yaml` (`images`/`documents`/`effort_levels`) + Meta bypass closure + `MODEL_LIMITS` OpenAI alignment (`D-01`), zero-file-read `inspect_turn_attachments()` (`D-02`), 80% `AUTO_COMPACT_PCT` + modality deterministic pre-filtering via `RoutingTurnSignals` (`D-03`), 1-survivor single-candidate & 0-survivor hold behavior (`D-04`), and context-only pre-filtering for `/btw` (`D-05`).

### Pending Todos

- [vSR-inspired model routing and thinking effort enhancements](todos/pending/2026-11-29-vsr-inspired-routing-and-effort-enhancements.md) (`routing`, medium — modality/context pre-filtering, SAAR cache-stickiness, `user_feedback` escalation, 1-RTT joint decision, declarative capability table)
- Monitor upstream issues `strands-agents/harness-sdk#6510` (`configure_gemini_for_model`), `#6521` (auto-retiring `build_meta_model`), and `#6522` (PR `#6525` — retire `configure_openai_for_model()` bridge in `strands_code_cli/model/resolve.py` once upstream `_openai_levels` releases, keeping `bedrock-mantle/openai.*` until upstream Mantle follow-up).
- Track retireable bridge `strands_code_cli/loop/subagent.py` (upstream `strands-agents/harness-sdk` `build_default_subagent` live-model & consumer post-init hook enhancement) and `strands_code_cli/policy/diff_gate.py:make_safe_search_tool` (`aws-samples/sample-strands-code-agent`).
- Track upstream `strands-agents/harness-sdk` `pydantic-monty==0.0.23` pin in `harness-py/pyproject.toml` — upgrade `pydantic-monty` (`1.7.0+`) once `strands-harness` lifts the pre-1.0 exact pin.

### Blockers/Concerns

- ⚠️ [Phase 21 / Future LOOP-05 Security] CVE-2026-18830 / CoreBreak boundary — `strands-agents` `event_loop_cycle` executes trailing `toolUse` blocks without model mediation; Phase 19.1/21 attached `RejectCallerToolUseHook` across all 3 agent sites (`policy/tool_use_guard.py`) and built `list[ContentBlock]` strictly from allowlisted `text`/`image`/`document` dicts; any future JSON/headless input (`LOOP-05`) or untrusted snapshot loader must keep stripping/rejecting caller-supplied `toolUse` blocks.

## Session Continuity

Last session: 2026-12-02T04:44:00Z
Stopped at: Phase 28 UAT complete (5/5 passed at a357699; UAT fixes 490534b & a357699)
Resume file: None — Run /gsd-secure-phase 28, /gsd-validate-phase 28, or /gsd-discuss-phase 29 next
