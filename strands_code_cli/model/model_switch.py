"""Mid-session provider switching: capabilities, model refs, fit & endpoint scoping (MODEL-01).

History conversion lives in :mod:`strands_code_cli.model.history`, catalog
discovery in :mod:`strands_code_cli.model.discovery`, and harness model
resolution/swapping in :mod:`strands_code_cli.model.resolve`.
"""

from __future__ import annotations

import re
from typing import Any

try:
    from strands_harness.models import supports_thinking as _harness_supports_thinking
except ImportError:  # harness predates supports_thinking: static fallback below
    _harness_supports_thinking = None

import strands_code_cli.model.model_capabilities as model_capabilities
from strands_code_cli.cost.live_pricing import ROUTE_PREFIXES
from strands_code_cli.model.provider_id import provider_of
from strands_code_cli.platform_io import has_unsafe_chars

MODEL_REFUSAL = "Model switches apply at the idle prompt — wait for the turn to finish."

UNARY_TOOL_MODE_NOTE = (
    "Note: streaming disabled for {model_id} (Bedrock unary tool mode)."
)

SUMMARY_LABEL = "Compaction summary preserved as text:"
"""Prefix marking text-ified Anthropic compaction summaries across switches."""

TRACE_LABEL = "Thinking trace (internal reasoning preserved as text):"
"""Prefix marking text-ified thinking (weak models mimic unlabeled traces).

Shape is load-bearing: the retired bracketed pseudo-tag muted Gemma
deterministically whenever tools were attached (single empty text delta,
~130 billed tokens — live bisect, 2026-09-27). This paren/colon shape
answers 3/3 on the same history.
"""

_REASONING_SUPPORT: tuple[
    tuple[str | None, str | None, str | None, str | None], ...
] = (
    # (provider, vendor, family, name-substring); None = wildcard.
    # Fallback when the harness has no supports_thinking (version drift):
    # only anthropic thinking is verified to round-trip; all else strips.
    # Nova 2 Lite accepts thinking blocks (live Converse probe, 2026-09-27)
    # but our harness-invoked turns run thinking-off, so no row: the
    # as-invoked verdict stays fail-closed until a thinking knob exists.
    (None, "anthropic", None, None),
    (None, "google", "gemini", None),
)
"""Fallback thinking allowlist when harness verdicts are unavailable."""

_MEDIA_LESS: tuple[tuple[str | None, str | None, str | None, str | None], ...] = (
    # FAIL-OPEN: image/video blocks are standard Converse format, so
    # unlisted ids keep them; only verified text-only models are listed.
    # The bedrock/openai row mirrors the harness _supports_media finding
    # (OpenAI-family Converse models reject image fields, failing turns).
    ("bedrock", "openai", None, None),
    # Bedrock Llama 3/4 is text-only while Meta Model API Muse models are multimodal.
    ("bedrock", "meta", "llama3", None),
    ("bedrock", "meta", "llama4", None),
    # OpenRouter Llama 3 models are text-only (unlike Llama 4 Maverick/Scout or ollama/llama3.2-vision).
    ("litellm", "meta-llama", None, "llama-3.3"),
    ("litellm", "meta-llama", None, "llama-3.1"),
    ("litellm", "meta-llama", None, "llama-3-"),
    (None, "deepseek", None, None),
    (None, "amazon", "titan", None),
    # Nova 1 only: generation-scoped substrings. Nova 2 Lite takes
    # TEXT+IMAGE+VIDEO (ListFoundationModels, us-west-2, 2026-09-27), so
    # bare "micro"/"lite" would wrongly strip its media.
    (None, "amazon", "nova", "nova-micro"),
    (None, "amazon", "nova", "nova-lite"),
    (None, None, None, "nemotron"),
)
"""Model ids without native media blocks (placeholder-text precedent)."""

_NO_STREAMING_TOOLS: tuple[
    tuple[str | None, str | None, str | None, str | None], ...
] = (
    # FAIL-OPEN: Bedrock-scoped verified rows only. Non-Bedrock routes
    # (OpenRouter, Ollama) do not share Bedrock's ConverseStream tool
    # restriction and stay streaming-capable.
    # Meta Llama 3/4 (us.meta.llama4-scout-17b, us.meta.llama3-3-70b,
    # us-west-2, 2026-09-27): Bedrock rejects ConverseStream + toolConfig.
    ("bedrock", "meta", "llama3", None),
    ("bedrock", "meta", "llama4", None),
    # Live probe (us-west-2, 2026-11-21): Bedrock rejects ConverseStream with
    # toolConfig on older Mistral and Writer Palmyra models while unary
    # Converse accepts toolConfig. Model-scoped (not vendor-wide) so newer
    # streaming-capable Mistral models (Large 3, Devstral 2, Ministral 3,
    # Magistral) and Palmyra Vision stay fail-open.
    ("bedrock", "mistral", "mistral", "mistral-large-2402"),
    ("bedrock", "mistral", "mistral", "mistral-large-2407"),
    ("bedrock", "mistral", "pixtral", "pixtral-large-2502"),
    ("bedrock", "writer", "palmyra", "palmyra-x4"),
    ("bedrock", "writer", "palmyra", "palmyra-x5"),
)
"""Bedrock model ids that reject tool use in streaming mode (disable streaming)."""

_CONVERT_FITS_PCT = 70.0
"""Convert-when-fits threshold: convert below this % of the new window."""

_OPENROUTER_PREFIX = "openrouter/"
"""Aggregator path segment seen through to the true vendor/model."""

_COMPOUND_FAMILIES = (("gpt", "oss"),)
_PURE_VENDOR_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]*")

_OPENAI_NON_REASONING_EXACT_OR_DASH = (
    "o1-mini",
    "o1-preview",
    "gpt-4.5",
    "gpt-4o",
    "gpt-4.1",
    "gpt-4-turbo",
    "gpt-4",
    "gpt-3.5",
)

_META_NON_CHAT_TOKENS: tuple[str, ...] = (
    "image",
    "voice",
    "transcribe",
    "audio",
    "sam-",
    "embed",
    "tts",
    "video",
    "moderation",
)

_REASONING_PROVIDERS = frozenset(
    {"bedrock", "bedrock-mantle", "anthropic", "google", "openai", "meta"}
)


def _base_key(entry: str) -> str:
    """Grouping key: the model id without routing wrappers.

    Strips ARN envelopes (``...inference-profile/<tail>``), ``provider/``
    prefixes, and cross-region routing prefixes (``global.``/``us.``/``eu.``)
    so one model invoked three ways groups once. Application profiles with
    custom names group alone under their own tail.
    """
    if entry.startswith("arn:"):
        tail = entry.rsplit("/", 1)[-1]
    elif "/" in entry:
        tail = entry.split("/", 1)[1]
        if tail.lower().startswith(_OPENROUTER_PREFIX):
            # Aggregator see-through: litellm/openrouter/qwen/qwen3-32b
            # groups and matches rules as qwen/qwen3-32b.
            tail = tail[len(_OPENROUTER_PREFIX) :]
    else:
        tail = entry
    low_tail = tail.lower()
    for prefix in ROUTE_PREFIXES:
        if low_tail.startswith(prefix) and "." in tail[len(prefix) :]:
            return tail[len(prefix) :]
    return tail


def normalize_model_ref(selection: str) -> str:
    """Map a display selection to its harness-resolvable model reference.

    Discovery keeps inference-profile ARNs verbatim (prefixes intact), but
    the harness provider splitter chokes on full ARNs — the profile-id tail
    (``us.anthropic....``) is the valid Bedrock Converse identifier and the
    form configs use. Anything else passes through untouched.

    Args:
        selection: Picker route or ``/model`` argument, verbatim.

    Returns:
        The tail profile id for ``:inference-profile/`` ARNs, else selection.
    """
    if selection.startswith("arn:") and ":inference-profile/" in selection:
        return selection.rsplit("/", 1)[-1]
    return selection


def model_id_of(model: Any, fallback: str) -> str:
    """Best-effort model id string for replies and table lookups."""
    explicit_ref = getattr(model, "_strands_model_ref", None)
    if isinstance(explicit_ref, str) and explicit_ref:
        return explicit_ref
    get_config = getattr(model, "get_config", None)
    if callable(get_config):
        try:
            config = get_config()
            if isinstance(config, dict) and isinstance(config.get("model_id"), str):
                return config["model_id"]
        except Exception:
            pass
    config = getattr(model, "config", None)
    model_id = getattr(config, "model_id", None)
    if isinstance(model_id, str):
        return model_id
    return fallback


def _provider_of(entry: str) -> str:
    """Provider owning an id (preserving ``litellm`` wrapper for rule matching)."""
    return provider_of(entry, unwrap_litellm=False)


def _vendor_of(entry: str) -> str:
    """Vendor owning an id: provider prefix, else the id's first segment.

    ``anthropic/claude-x`` -> ``anthropic``; ``bedrock/global.anthropic.x``,
    ``bedrock-mantle/openai.x``, and bare/profile ids normalize through
    :func:`_base_key` first.
    """
    if "/" in entry and not entry.startswith("arn:"):
        provider, _, rest = entry.partition("/")
        low_prov = provider.lower()
        if low_prov in ("bedrock", "bedrock-mantle"):
            entry = rest
        elif rest.lower().startswith(_OPENROUTER_PREFIX):
            return rest[len(_OPENROUTER_PREFIX) :].split("/", 1)[0].lower()
        else:
            return low_prov
    return _base_key(entry).split(".", 1)[0].lower()


def _infer_bare_vendor(base: str) -> tuple[str, str] | None:
    """Infer ``(vendor, rest)`` for bare provider-stripped catalog ids."""
    lowered = base.lower()
    if lowered == "gemini" or lowered.startswith("gemini-"):
        return ("google", base)
    if lowered.startswith("claude-"):
        return ("anthropic", base)
    if lowered.startswith("gpt-"):
        return ("openai", base)
    if lowered in ("o1", "o3") or lowered.startswith(("o1-", "o3-", "o4-")):
        return ("openai", base)
    if lowered.startswith("muse-"):
        return ("meta", base)
    return None


def _vendor_family(base: str) -> tuple[str, str]:
    """Split a base model key into ``(vendor, family)``.

    Vendor is the first dot segment (``anthropic``) when pure alphanumeric;
    family is the first dash token of the remainder (``claude``, ``nova``,
    ``gemma``), except known compound families (``gpt-oss`` vs ``gpt``)
    which keep two tokens. Bare ``gemini-*``, ``claude-*``, ``gpt-*``, and
    ``o1``/``o3``/``o4-*`` catalog ids infer their vendor cleanly while
    unknown decimal-dotted ids stay grouped under themselves.
    """
    if "/" in base:
        vendor, _, rest = base.partition("/")
    else:
        prefix, dot, rest = base.partition(".")
        if dot and _PURE_VENDOR_RE.fullmatch(prefix):
            vendor = prefix
        else:
            inferred = _infer_bare_vendor(base)
            if inferred is None:
                return (base, base)
            vendor, rest = inferred
    tokens = rest.split("-")
    if len(tokens) >= 2 and (tokens[0], tokens[1]) in _COMPOUND_FAMILIES:
        return (vendor, "-".join(tokens[:2]))
    return (vendor, tokens[0])


def _matches_constraints(
    provider: str | None,
    vendor: str | None,
    family: str | None,
    name_part: str | None,
    model_id: str,
    base: str,
    entry_family: str,
) -> bool:
    """Shared constraint check for capability rules and user overrides."""
    checks = (
        (provider, _provider_of(model_id)),
        (vendor, _vendor_of(model_id)),
        (family, entry_family),
    )
    if any(expected is not None and expected != actual for expected, actual in checks):
        return False
    return name_part is None or name_part in base


def _rule_matches(
    rule: tuple[str | None, str | None, str | None, str | None], model_id: str
) -> bool:
    """True when a (provider, vendor, family, name-substring) rule matches."""
    provider, vendor, family, name_part = rule
    base = _base_key(model_id).lower()
    _, entry_family = _vendor_family(base)
    return _matches_constraints(
        provider, vendor, family, name_part, model_id, base, entry_family
    )


def _override_verdict(model_id: str, field: str) -> bool | None:
    """First matching user override for ``field`` (file order), else None."""
    base = _base_key(model_id).lower()
    _, entry_family = _vendor_family(base)
    for rule in model_capabilities.active_overrides():
        if not _matches_constraints(
            rule.provider,
            rule.vendor,
            rule.family,
            rule.name_contains,
            model_id,
            base,
            entry_family,
        ):
            continue
        value = getattr(rule, field)
        if value is not None:
            return value
    return None


def upstream_supports_meta() -> bool:
    """Return True once strands-harness natively registers the ``meta`` provider."""
    try:
        import strands_harness.models as harness_models
    except ImportError:
        return False
    return "meta" in getattr(harness_models, "_PROVIDERS", {})


def _openai_family_tail(normalized: str) -> str | None:
    """Return lowercase OpenAI model tail for ``openai/`` or ``bedrock-mantle/openai.*``."""
    provider = _provider_of(normalized)
    tail = _base_key(normalized).lower()
    if provider == "openai":
        return tail
    if provider == "bedrock-mantle" and tail.startswith("openai."):
        return tail[len("openai.") :]
    return None


def _is_openai_non_reasoning(base_key: str) -> bool:
    """True for OpenAI chat models that reject Responses reasoning.effort."""
    if "chat-latest" in base_key or base_key.startswith("chatgpt-"):
        return True
    return any(
        base_key == prefix or base_key.startswith(f"{prefix}-")
        for prefix in _OPENAI_NON_REASONING_EXACT_OR_DASH
    )


def _has_dash_prefix(base_key: str, prefixes: tuple[str, ...]) -> bool:
    """Token-boundary prefix check for exact model id or ``<prefix>-*`` snapshots."""
    return any(
        base_key == prefix or base_key.startswith(f"{prefix}-") for prefix in prefixes
    )


def _is_meta_chat_model(model_id: str) -> bool:
    """True for Responses-capable Meta Muse chat/reasoning model ids."""
    if not isinstance(model_id, str):
        return False
    stripped = model_id.strip()
    if not stripped or has_unsafe_chars(stripped):
        return False
    lowered = stripped.lower()
    if any(token in lowered for token in _META_NON_CHAT_TOKENS):
        return False
    return lowered.startswith("muse-")


def _harness_thinking_verdict(model_id: str) -> bool | None:
    """Query harness ``supports_thinking`` fail-soft, returning None when unavailable."""
    if _harness_supports_thinking is None:
        return None
    query = (
        f"bedrock/{_base_key(model_id)}" if model_id.startswith("arn:") else model_id
    )
    try:
        return bool(_harness_supports_thinking(query))
    except Exception:
        return None


def supports_reasoning(model_id: str) -> bool:
    """True when the harness verifies thinking support (fail-closed).

    User overrides win first; then bedrock, bedrock-mantle, anthropic,
    google, openai, and meta ids evaluate reasoning support. Aggregators
    strip, since adapter translation of thinking blocks is unverified there.
    Without harness support, the static allowlist is the fallback — still
    fail-closed.
    """
    hit = _override_verdict(model_id, "reasoning")
    if hit is not None:
        return hit
    provider = _provider_of(model_id)
    if provider not in _REASONING_PROVIDERS:
        return False
    tail = _openai_family_tail(normalize_model_ref(model_id))
    if tail is not None and _is_openai_non_reasoning(tail):
        return False
    if provider == "meta" and not upstream_supports_meta():
        return _is_meta_chat_model(_base_key(model_id))
    harness_verdict = _harness_thinking_verdict(model_id)
    if harness_verdict is not None:
        return harness_verdict
    return any(_rule_matches(rule, model_id) for rule in _REASONING_SUPPORT)


def supports_media(model_id: str) -> bool:
    """True unless the id matches a verified media-less rule (fail-open).

    User overrides win first.
    """
    hit = _override_verdict(model_id, "media")
    if hit is not None:
        return hit
    return not any(_rule_matches(rule, model_id) for rule in _MEDIA_LESS)


def supports_streaming_tools(model_id: str) -> bool:
    """True unless the id is verified to reject streaming tool use.

    Fail-open: unlisted ids are assumed fine (only verified rows warn).
    User overrides win first. Advisory only — it gates warnings, never
    conversion: a warning cannot brick a model the verdict got wrong.
    """
    hit = _override_verdict(model_id, "streaming_tools")
    if hit is not None:
        return hit
    return not any(_rule_matches(rule, model_id) for rule in _NO_STREAMING_TOOLS)


def same_vendor(first_id: str, second_id: str) -> bool:
    """True when both ids normalize to the same vendor (thinking chain)."""
    return _vendor_of(first_id) == _vendor_of(second_id)


def same_provider(first_id: str, second_id: str) -> bool:
    """True when both normalized ids route through the same provider API."""
    return _provider_of(normalize_model_ref(first_id)) == _provider_of(
        normalize_model_ref(second_id)
    )


def estimate_fit(
    messages: list[dict[str, Any]], new_id: str, *, model: Any = None
) -> tuple[bool, float | None, int]:
    """Estimate whether converted history fits the new model's window.

    Token estimate is the local char/4 heuristic over serialized text (cheap,
    offline; never the native CountTokens API). Unknown window -> ``(True,
    None, tokens)``: convert, never force-compact on a guess (D-02).

    Args:
        messages: Converted history to measure.
        new_id: Target model id string.
        model: Optional live model instance for runtime window lookup.

    Returns:
        ``(fits, pct, tokens)`` with pct None when the window is unknown.
    """
    from strands_code_cli.cost.cost_context import estimate_messages_tokens, window_for

    tokens = estimate_messages_tokens(messages)
    window = window_for(new_id, model=model)
    if window is None:
        return (True, None, tokens)
    pct = tokens / window * 100.0
    return (pct < _CONVERT_FITS_PCT, pct, tokens)


def scoped_base_url(
    base_url: str | None,
    owner_provider: str | None,
    target_model: str | None,
) -> str | None:
    """Return ``base_url`` only when ``target_model`` matches ``owner_provider``."""
    if not base_url:
        return None
    if not owner_provider or not target_model:
        return base_url
    norm = normalize_model_ref(target_model)
    target_prov = provider_of(norm, unwrap_litellm=True)
    return base_url if target_prov == owner_provider else None
