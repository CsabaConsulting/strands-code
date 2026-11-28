---
last_mapped_commit: fcf62da
last_mapped_at: 2026-11-28
---
# External Integrations

**Analysis Date:** 2026-11-28

## Model Providers (8 Configured Providers)

- **Amazon Bedrock** (`bedrock/`, bare ARN/model IDs) — Default when AWS credentials are resolved (`AWS_BEARER_TOKEN_BEDROCK` or standard boto3 chain); optional `agentcore` extra adds `boto3` Bedrock catalog discovery and remote `AgentCorePythonInterpreter`. Preemptive `streaming=False` for `_NO_STREAMING_TOOLS` models (Mistral/Pixtral/Writer/Bedrock Llama).
- **Bedrock Mantle** (`bedrock-mantle/`) — Normalized via `model/provider_id.py:provider_of()` with OpenAI-family effort clamping and keyless/custom `base_url` parity.
- **Google Gemini** (`google/`, `gemini` extra) — `GOOGLE_API_KEY`, `GEMINI_API_KEY`, or Vertex ADC (`GOOGLE_GENAI_USE_VERTEXAI`); `configure_gemini_for_model()` guards Gemini 2.5 vs 3.8/4 `thinking_config` and strips `reasoningSignature` across vendor boundaries.
- **OpenAI** (`openai/`, `openai` extra) — Native Responses API default (`effort`, `CacheConfig`, native `web_search`) plus opt-in `api_mode: chat` (`OpenAIModel`), per-model effort clamping (`configure_openai_for_model()`), and live `/v1/models` discovery.
- **Anthropic** (`anthropic/`, `anthropic` extra) — Direct Messages API with exclusive cache token accounting, `same_provider` signed thinking + `SummaryBlock` isolation, and 24h `anthropic-models.json` capability caching.
- **Meta Model API / Muse** (`meta/`, `meta` extra) — Thin auto-retiring adapter (`build_meta_model()` in `model/resolve.py`) on `OpenAIResponsesModel` targeting `https://api.meta.ai/v1` (`MODEL_API_KEY` / `META_API_KEY` / `META_BASE_URL`) with isolated client args and 50x contributor cache `/cost` rates.
- **LiteLLM / OpenRouter** (`litellm/`, `litellm` extra) — `OPENROUTER_API_KEY` and generic OpenAI-compatible gateways via `base_url` + `"not-required"` keyless fallback.
- **Ollama** (`ollama/`, `ollama` extra) — Local/proxied models (`OLLAMA_HOST`, `OLLAMA_API_KEY` suppressed on loopback).

## Decision Routing (`DecisionModel`)

- `strands_code_cli/routing/transports.py` implements 5 engines bridged synchronously via `run_decision_sync()` with `httpx.AsyncClient(timeout=10.0, follow_redirects=False)` and strict `64 KiB` body fitting:
  1. `native` — `TypeSafeDecisionModel` (`TYPESAFE_API_KEY`, `https://api.typesafe.ai/v1/systemone`, computed `$0.042/1M` spend)
  2. `openrouter` — `OpenRouterDecisionModel` (`OPENROUTER_API_KEY`, `https://openrouter.ai/api/alpha/decisions`, actual `usage.cost`)
  3. `local` — `OllamaDecisionModel` (`/v1/systemone`, loopback bearer suppression)
  4. `decisions_api` — `DecisionsAPIDecisionModel` (`JEV_API_KEY`, `https://decisionapi.net/api/alpha/decisions`, cost n/a)
  5. `llm` — `LLMDecisionModel` (any `resolve_harness_model` ID with `uncertainty=True` hold and estimated `/cost` lane)

## Execution, Policy & Containment

- **Monty Rust Python VM (`pydantic-monty`):** Process-isolated shared worker pool (`strands_code_cli/policy/monty.py`) backing `python_repl` and `CodeactStint` (`256 MiB` RAM, `60s` timeout, `200` recursion, `4 MiB` stdout cap, `os=None` + AST denied imports), wired to host `read`/`write`/`edit`/`shell` callbacks inside `policy/codeact.py`.
- **Strands Box (`0.3.1+`) & Dogwood (`strands_code_cli/sandbox/`):** Host-only `~/.config/strands-box/repos/<slug>-<hash8>/` generator (`box.toml` + MFOTL `policy.dw`) with 8-provider + `--allow-github-skills` egress profiles, `uv`/Monty exec path resolution, `STRANDS_BOX=1` `sh -c` alignment, and `strands-code box init|doctor|run`.
- **Intervention Gate (`strands_code_cli/policy/policy_gate.py`):** `PolicyGateHandler(InterventionHandler)` with main-thread `ApprovalBroker` prompts, per-agent `id(agent)` / `read_only_agents` tracking, SHA-256 `BatchState`, and `RejectCallerToolUseHook`.

## Pricing, Marketplaces & Evals

- **Live Pricing (`strands_code_cli/cost/live_pricing.py`):** 24h `0o600` symlink-refused JSON caches (`platformdirs.user_cache_dir("strands-code")`) fetching AWS Price List (`us-west-2` / regional), OpenRouter models, LiteLLM cost table, and Anthropic model metadata.
- **Remote Skill Marketplaces (`strands_code_cli/memory/marketplace.py`):** Pure-HTTPS `httpx` GitHub commit/tarball & local catalog installer with redirect auth stripping, deny-first unpack (`25 MiB` / `256` files), SHA-256 `./.agent/skills-lock.json`, and `AgentSkills` sync.
- **Agent Evals (`scripts/evals/`):** `strands-agents-evals>=1.10` (`TrajectoryEvaluator`, `ToolParameterAccuracyEvaluator`, `ActorSimulator`, `RedTeamExperiment` with `Crescendo`/`Goat`/`Pair` strategies) + `StrandsInMemorySessionMapper` / OTel `InMemorySpanExporter`.

---
*Integrations resynced for v2.0 Phase 23: 2026-11-28*
