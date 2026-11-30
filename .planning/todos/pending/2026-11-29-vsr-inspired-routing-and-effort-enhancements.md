---
created: 2026-11-29T16:45:00-08:00
title: vSR-inspired model routing and thinking effort enhancements
area: routing
priority: medium
source: https://github.com/vllm-project/semantic-router & https://www.kdnuggets.com/10-github-repositories-to-master-ai-decision-models
files:
  - strands_code_cli/loop/core.py
  - strands_code_cli/loop/routing_hook.py
  - strands_code_cli/routing/core.py
  - strands_code_cli/routing/questions.py
  - strands_code_cli/model/resolve.py
  - strands_code_cli/model/model_capabilities.py
---

## Problem & Context

Explored `vllm-project/semantic-router` (vSR, v0.3 Themis) against `strands-code`'s pre-turn router. While vSR is a server-side Envoy `ExtProc` proxy (wrong layer for a local CLI), five of its signal-driven routing and continuity mechanisms directly address blind spots in `strands-code`'s current stateless, 2-RTT router.

## 5 Enhancements to Carry Forward

### 1. Hard Modality & Context-Window Pre-Filtering (`modality` / `context` signals)
- **Current gap:** `_route_pre_turn()` runs *before* `prepare_turn_prompt()` resolves `@image`/`@pdf` attachments (`strands_code_cli/loop/core.py:971-987`), and `build_model_question()` (`strands_code_cli/routing/questions.py:38-49`) sends every configured candidate regardless of accumulated conversation size.
- **Enhancement:** Deterministically inspect attachment modalities (vision/PDF requirements) and current `agent.messages` token count *before* building `pick_model` / `pick_effort`, excluding candidates that literally cannot serve the attachment modality or fit the context window. Zero heuristic guessing — only hard capability constraints.

### 2. SAAR — Session-Aware & Prefix-Cache-Aware Economics
- **Current gap:** `gate_model()` (`strands_code_cli/routing/core.py:210-237`) breaks near-ties by raw catalog price, and `route_cost_delta()` (`strands_code_cli/routing/questions.py:84-96`) estimates cost over the single `ask` text alone while ignoring accumulated history.
- **Enhancement:** On warm multi-turn sessions (e.g., 60K+ tokens), switching providers discards prompt/KV-cache locality and triggers a cold prefill + history conversion — often costing *more* than staying put. Make tie-breaks and `route_cost_delta()` cache-sticky (favor `current_model` on near-ties, price history-aware prefill/cache deltas rather than single-ask text, and support an optional `switch_margin` hysteresis when leaving a large warm context).

### 3. Multi-Turn `user_feedback` / Escalation Signal
- **Current gap:** `build_decision_state()` (`strands_code_cli/routing/questions.py:21-27`) sends only `{ask, directives, side}` with zero turn context.
- **Enhancement:** Short follow-up corrections (`"no, that's still failing"`, `"try again"`) look trivial to a stateless decider and can route right back to a small model at `low` effort. Pass tiny, privacy-safe, non-history metadata (`prev_model`, `prev_effort`, `prev_turn_failed` / retry cue) in `state` so the decision model can escalate naturally without sending chat history, tool outputs, or file contents.

### 4. Unified 1-RTT Model + Effort Decision
- **Current gap:** Every multi-candidate ask makes two sequential decision calls: `pick_model`, then `pick_effort` (`strands_code_cli/routing/core.py:594-631`).
- **Enhancement:** System One's `questions` payload already supports multiple questions in one request. Ask `pick_model` + a canonical `pick_effort` in a single 1-RTT request, snapping/validating against the picked candidate's `levels` (falling back to a second call only when the picked candidate uses a non-standard level set), cutting routing latency nearly in half.

### 5. Declarative `reasoning_families` / Capability Table
- **Current gap:** Provider effort quirks and capabilities are spread across `strands_code_cli/model/resolve.py` and `strands_code_cli/model/model_capabilities.py` (alongside retireable upstream bridges).
- **Enhancement:** Consolidate per-family effort levels, streaming-tool support, and attachment modality support into a single declarative capability table so pre-filtering, effort validation, and switch resolution stay in sync.

## Deliberately Skip (Guardrails — Do NOT Import from vSR)

- **Semantic Cache (HNSW/Redis):** Coding sessions mutate local files; returning cached answers to paraphrased asks is unsafe when workspace state changes.
- **Envoy `ExtProc` / proxy sidecar / `HaluGate`:** Server-side multi-tenant infra; out of scope for a `uv`-installed local CLI that already enforces `PolicyGateHandler`, `DiffGate`, credential scrubbing, and `ToolUseGuard`.
- **Keyword or length heuristics for model selection:** Preserves the calibrated `DecisionModel` invariant in `docs/ROUTING.md:34-35` (*"short asks can still mean deep work"*). Deterministic pre-filters apply strictly to hard capability/context constraints, never topic or length guesses.
