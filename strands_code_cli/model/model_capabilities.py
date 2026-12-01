"""User capability overrides for model history conversion (aider-style).

Users meet new model families before shipped tables do. This file lets them
correct a verdict without waiting for a release::

    overrides:
      - match: {provider: bedrock, vendor: amazon, family: nova}
        reasoning: true
      - match: {name_contains: gpt-oss}
        media: true

Precedence (first match wins, file order): user file → harness verdict →
static fallback. All keys optional inside ``match``; an empty match targets
every model. Unknown *match* keys skip the whole entry (ignoring them would
silently widen the rule); malformed entries warn and skip — a typo here must
never break startup or conversion.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import platformdirs
import yaml

from strands_code_cli.platform_io import APP_CONFIG_DIR_NAME, refuse_symlink

logger = logging.getLogger(__name__)

_CAPABILITIES_FILE_NAME = "model-capabilities.yaml"

_MATCH_KEYS = {"provider", "vendor", "family", "name_contains"}
_ENTRY_KEYS = {
    "match",
    "reasoning",
    "media",
    "images",
    "documents",
    "streaming_tools",
    "effort_levels",
}
_BOOL_EFFECT_FIELDS = ("reasoning", "media", "images", "documents", "streaming_tools")

VALID_EFFORT_LEVELS: frozenset[str] = frozenset(
    {"auto", "off", "minimal", "low", "medium", "high", "xhigh", "max"}
)

_INVALID = object()


@dataclass(frozen=True)
class ReasoningFamilySpec:
    """Declarative reasoning effort specification for a model family."""

    levels: tuple[str, ...]
    supports_none: bool = False


META_EFFORT_SPEC = ReasoningFamilySpec(
    ("minimal", "low", "medium", "high", "xhigh", "max"),
    supports_none=False,
)

_LOW_MED_HIGH = ReasoningFamilySpec(("low", "medium", "high"), supports_none=False)
_GPT5_SPEC = ReasoningFamilySpec(
    ("minimal", "low", "medium", "high"), supports_none=False
)
_GPT51_SPEC = ReasoningFamilySpec(("none", "low", "medium", "high"), supports_none=True)
_GPT52_SPEC = ReasoningFamilySpec(
    ("none", "low", "medium", "high", "xhigh"), supports_none=True
)
_LOW_TO_XHIGH = ReasoningFamilySpec(
    ("low", "medium", "high", "xhigh"), supports_none=False
)

OPENAI_PREFIX_EFFORT_SPECS: tuple[tuple[tuple[str, ...], ReasoningFamilySpec], ...] = (
    (("gpt-oss",), _LOW_MED_HIGH),
    (("o1", "o3", "o4"), _LOW_MED_HIGH),
    (("gpt-5.1",), _GPT51_SPEC),
    (("gpt-5.2", "gpt-5.4", "gpt-5.5"), _GPT52_SPEC),
    (
        ("gpt-5.6", "gpt-6-astra", "gpt-6-luna", "gpt-6.1-sol", "gpt-6.1-terra"),
        _LOW_TO_XHIGH,
    ),
)

MEDIA_LESS_RULES: tuple[tuple[str | None, str | None, str | None, str | None], ...] = (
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
"""Model ids without native image/video/document media blocks (placeholder-text precedent)."""

DOCUMENT_LESS_ONLY_RULES: tuple[
    tuple[str | None, str | None, str | None, str | None], ...
] = (
    ("meta", None, None, None),
    ("ollama", None, None, None),
)
"""Model routes that accept images but not native binary document blocks."""

NO_STREAMING_TOOLS_RULES: tuple[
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


def _has_dash_prefix(base_key: str, prefixes: tuple[str, ...]) -> bool:
    """Token-boundary prefix check for exact model id or ``<prefix>-*`` snapshots."""
    return any(
        base_key == prefix or base_key.startswith(f"{prefix}-") for prefix in prefixes
    )


def _openai_special_effort_spec(base_key: str) -> ReasoningFamilySpec | None:
    """Resolve ``-pro`` and ``-codex`` OpenAI reasoning suffixes before prefix lookup."""
    if base_key.endswith("-pro") or "-pro-" in base_key:
        if base_key.startswith(("gpt-5.2", "gpt-5.4", "gpt-5.5")):
            return ReasoningFamilySpec(("medium", "high", "xhigh"), supports_none=False)
        return ReasoningFamilySpec(("medium", "high"), supports_none=False)
    if "-codex" in base_key:
        if base_key.startswith(("gpt-5.2", "gpt-5.3", "gpt-5.4", "gpt-5.5")):
            return _LOW_TO_XHIGH
        return _LOW_MED_HIGH
    return None


def _openai_prefix_lookup(base_key: str) -> ReasoningFamilySpec | None:
    """Match OpenAI family prefix specs from ``OPENAI_PREFIX_EFFORT_SPECS``."""
    if base_key == "o4":
        return None
    for prefixes, spec in OPENAI_PREFIX_EFFORT_SPECS:
        if _has_dash_prefix(base_key, prefixes):
            return spec
    if _has_dash_prefix(base_key, ("gpt-5",)) or base_key.startswith("gpt-5.0"):
        return _GPT5_SPEC
    return _LOW_TO_XHIGH if base_key.startswith("gpt-6.2-") else None


def openai_effort_spec(base_key: str) -> ReasoningFamilySpec | None:
    """Return ``ReasoningFamilySpec`` for OpenAI reasoning tails."""
    special = _openai_special_effort_spec(base_key)
    return special if special is not None else _openai_prefix_lookup(base_key)


@dataclass(frozen=True)
class CapabilityOverride:
    """One normalized override rule (None fields are wildcards)."""

    provider: str | None = None
    vendor: str | None = None
    family: str | None = None
    name_contains: str | None = None
    reasoning: bool | None = None
    media: bool | None = None
    images: bool | None = None
    documents: bool | None = None
    streaming_tools: bool | None = None
    effort_levels: tuple[str, ...] | None = None


def default_capabilities_path() -> Path:
    """User override file path (platformdirs home, never repo-relative)."""
    return (
        Path(platformdirs.user_config_dir(APP_CONFIG_DIR_NAME))
        / _CAPABILITIES_FILE_NAME
    )


def load_capability_overrides(
    path: str | Path | None = None,
) -> list[CapabilityOverride]:
    """Load override rules fail-soft: problems yield warnings, never raises.

    Raises:
        ValueError: Only when the path is a symlink (same policy as config).
    """
    resolved = Path(path) if path is not None else default_capabilities_path()
    refuse_symlink(resolved, "capability overrides", max_ancestors=1)
    if not resolved.exists():
        return []
    try:
        data = yaml.safe_load(resolved.read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        logger.warning("Ignoring unreadable capability overrides: %s", exc)
        return []
    if data is None:
        return []
    if not isinstance(data, dict) or not isinstance(data.get("overrides"), list):
        logger.warning(
            "Ignoring malformed capability overrides (want mapping with 'overrides' list)"
        )
        return []
    rules: list[CapabilityOverride] = []
    for pos, entry in enumerate(data["overrides"]):
        rule = _parse_entry(entry, pos)
        if rule is not None:
            rules.append(rule)
    logger.info("Loaded %d capability override(s) from %s", len(rules), resolved)
    return rules


def _parse_match_fields(entry: dict[object, object], pos: int) -> dict[str, str] | None:
    """Validate and lowercase the optional ``match`` mapping on one override."""
    raw_match = entry.get("match")
    match = {} if raw_match is None else raw_match
    if not isinstance(match, dict):
        logger.warning("Ignoring capability override #%d ('match' not a mapping)", pos)
        return None
    unknown_match = set(match) - _MATCH_KEYS
    if unknown_match:
        logger.warning(
            "Ignoring capability override #%d (unknown match keys: %s)",
            pos,
            sorted(unknown_match),
        )
        return None
    normalized: dict[str, str] = {}
    for key, value in match.items():
        if not isinstance(value, str):
            logger.warning(
                "Ignoring capability override #%d (match %r not a string)", pos, key
            )
            return None
        normalized[key] = value.lower()
    return normalized


def _parse_effect_fields(
    entry: dict[object, object], pos: int
) -> dict[str, bool] | None:
    """Validate optional boolean capability effect fields on one override."""
    effects: dict[str, bool] = {}
    for field in _BOOL_EFFECT_FIELDS:
        value = entry.get(field)
        if value is not None and not isinstance(value, bool):
            logger.warning(
                "Ignoring capability override #%d (%r not true/false)", pos, field
            )
            return None
        if value is not None:
            effects[field] = value
    return effects


def _normalize_effort_token(item: object) -> str | None:
    """Normalize one ``effort_levels`` item (YAML 1.1 ``False`` -> ``'off'``)."""
    if item is False:
        return "off"
    if isinstance(item, str):
        token = item.strip().lower()
        return token if token in VALID_EFFORT_LEVELS else None
    return None


def _parse_effort_levels(
    entry: dict[object, object], pos: int
) -> tuple[str, ...] | None | object:
    """Validate optional ``effort_levels`` list on one override."""
    if "effort_levels" not in entry:
        return None
    raw = entry["effort_levels"]
    if not isinstance(raw, list) or not raw:
        logger.warning(
            "Ignoring capability override #%d ('effort_levels' must be non-empty list)",
            pos,
        )
        return _INVALID
    levels: list[str] = []
    for item in raw:
        token = _normalize_effort_token(item)
        if token is None:
            logger.warning(
                "Ignoring capability override #%d (invalid effort level %r)",
                pos,
                item,
            )
            return _INVALID
        levels.append(token)
    return tuple(dict.fromkeys(levels))


def _parse_entry(entry: object, pos: int) -> CapabilityOverride | None:
    """Normalize one entry; warn and return None when it cannot be trusted."""
    if not isinstance(entry, dict):
        logger.warning("Ignoring capability override #%d (not a mapping)", pos)
        return None
    unknown = set(entry) - _ENTRY_KEYS
    if unknown:
        logger.warning(
            "Ignoring capability override #%d (unknown keys: %s)", pos, sorted(unknown)
        )
        return None
    normalized = _parse_match_fields(entry, pos)
    if normalized is None:
        return None
    effects = _parse_effect_fields(entry, pos)
    if effects is None:
        return None
    effort_levels = _parse_effort_levels(entry, pos)
    if effort_levels is _INVALID:
        return None
    resolved_levels = effort_levels if isinstance(effort_levels, tuple) else None
    return CapabilityOverride(
        provider=normalized.get("provider"),
        vendor=normalized.get("vendor"),
        family=normalized.get("family"),
        name_contains=normalized.get("name_contains"),
        reasoning=effects.get("reasoning"),
        media=effects.get("media"),
        images=effects.get("images"),
        documents=effects.get("documents"),
        streaming_tools=effects.get("streaming_tools"),
        effort_levels=resolved_levels,
    )


_overrides_cache: list[CapabilityOverride] | None = None


def active_overrides() -> list[CapabilityOverride]:
    """Cached override rules (loaded once; restart picks up file changes)."""
    global _overrides_cache
    if _overrides_cache is None:
        _overrides_cache = load_capability_overrides()
    return _overrides_cache


def _reset_overrides_cache() -> None:
    """Drop the cache (tests only)."""
    global _overrides_cache
    _overrides_cache = None
