"""Provider credential presence & env endpoint helpers (Layer 6 ``model/``)."""

from __future__ import annotations

import os
from collections.abc import Mapping

from strands_code_cli.model.provider_config import _validate_base_url
from strands_code_cli.platform_io import nonempty_env

META_DEFAULT_BASE_URL = "https://api.meta.ai/v1"

PROVIDER_ENV_KEYS: dict[str, tuple[str, ...]] = {
    "anthropic": ("ANTHROPIC_API_KEY",),
    "openai": ("OPENAI_API_KEY",),
    "meta": ("MODEL_API_KEY", "META_API_KEY"),
    "openrouter": ("OPENROUTER_API_KEY", "LITELLM_API_KEY"),
}

AMBIENT_DEFAULT_MODELS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("anthropic/claude-sonnet-5-5", ("ANTHROPIC_API_KEY",)),
    ("openai/gpt-6.2-sol", ("OPENAI_API_KEY",)),
    ("meta/muse-spark-1.3-contributor", ("MODEL_API_KEY", "META_API_KEY")),
)

LITELLM_ANY_KEYS = (
    "OPENROUTER_API_KEY",
    "LITELLM_API_KEY",
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
    "MODEL_API_KEY",
    "META_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
)


def is_google_vertex_enabled(env: Mapping[str, str] | None = None) -> bool:
    """Match google.genai BaseApiClient Vertex AI env precedence and truthiness."""
    source = os.environ if env is None else env
    ent = source.get("GOOGLE_GENAI_USE_ENTERPRISE")
    if ent is not None:
        return ent.lower() in ("true", "1")
    vtx = source.get("GOOGLE_GENAI_USE_VERTEXAI")
    if vtx is not None:
        return vtx.lower() in ("true", "1")
    return False


def has_google_credentials(env: Mapping[str, str] | None = None) -> bool:
    """Return True when valid Gemini API key or Vertex ADC configuration is set."""
    has_key = nonempty_env("GOOGLE_API_KEY", env) or nonempty_env("GEMINI_API_KEY", env)
    if is_google_vertex_enabled(env):
        return not has_key and nonempty_env("GOOGLE_CLOUD_PROJECT", env)
    return has_key


def has_openai_credentials(env: Mapping[str, str] | None = None) -> bool:
    """Return True when non-empty OpenAI API key presence is configured."""
    return nonempty_env("OPENAI_API_KEY", env)


def has_anthropic_credentials(env: Mapping[str, str] | None = None) -> bool:
    """Return True when non-empty Anthropic API key presence is configured."""
    return nonempty_env("ANTHROPIC_API_KEY", env)


def has_meta_credentials(env: Mapping[str, str] | None = None) -> bool:
    """Return True when non-empty Meta Model API key presence is configured."""
    return nonempty_env("MODEL_API_KEY", env) or nonempty_env("META_API_KEY", env)


def has_litellm_credentials(env: Mapping[str, str] | None = None) -> bool:
    """Return True when any recognized LiteLLM/OpenRouter backend key is set."""
    return any(nonempty_env(key, env) for key in LITELLM_ANY_KEYS)


def _first_nonempty_key(
    keys: tuple[str, ...], env: Mapping[str, str] | None = None
) -> str | None:
    """Return the first stripped non-empty value for ``keys`` from ``env``."""
    source = os.environ if env is None else env
    for name in keys:
        val = (source.get(name) or "").strip()
        if val:
            return val
    return None


def litellm_gateway_api_key(
    model_ref: str, env: Mapping[str, str] | None = None
) -> str | None:
    """Return provider-scoped API key for ``litellm/`` gateways (never OPENAI_API_KEY)."""
    lowered = (model_ref or "").strip().lower()
    order = (
        ("OPENROUTER_API_KEY", "LITELLM_API_KEY")
        if lowered.startswith("litellm/openrouter/")
        else ("LITELLM_API_KEY", "OPENROUTER_API_KEY")
    )
    return _first_nonempty_key(order, env)


def meta_api_key(env: Mapping[str, str] | None = None) -> str | None:
    """Return configured Meta API key (MODEL_API_KEY primary, META_API_KEY fallback)."""
    return _first_nonempty_key(("MODEL_API_KEY", "META_API_KEY"), env)


def _validated_env_base_url(
    env_name: str, env: Mapping[str, str] | None = None
) -> str | None:
    """Return validated, trailing-slash-stripped env base URL, or None if unset."""
    source = os.environ if env is None else env
    raw = (source.get(env_name) or "").strip()
    if not raw:
        return None
    _validate_base_url(raw)
    return raw.rstrip("/")


def openai_base_url(env: Mapping[str, str] | None = None) -> str | None:
    """Return validated OpenAI base URL override from ``OPENAI_BASE_URL``, else None."""
    return _validated_env_base_url("OPENAI_BASE_URL", env)


def anthropic_base_url(env: Mapping[str, str] | None = None) -> str | None:
    """Return validated Anthropic base URL override from ``ANTHROPIC_BASE_URL``, else None."""
    return _validated_env_base_url("ANTHROPIC_BASE_URL", env)


def meta_custom_base_url(env: Mapping[str, str] | None = None) -> str | None:
    """Return validated non-default Meta base URL from ``META_BASE_URL``, else None."""
    cleaned = _validated_env_base_url("META_BASE_URL", env)
    if cleaned == META_DEFAULT_BASE_URL:
        return None
    return cleaned


def meta_base_url(env: Mapping[str, str] | None = None) -> str:
    """Return validated Meta Model API base URL (defaulting to api.meta.ai/v1)."""
    return _validated_env_base_url("META_BASE_URL", env) or META_DEFAULT_BASE_URL
