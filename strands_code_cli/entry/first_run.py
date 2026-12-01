"""Provider-aware startup credential preflight and ambient model auto-pick."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable

import typer

from strands_code_cli.model.credentials import (
    AMBIENT_DEFAULT_MODELS,
    LITELLM_ANY_KEYS,
    META_DEFAULT_BASE_URL,
    PROVIDER_ENV_KEYS,
    has_google_credentials,
    is_google_vertex_enabled,
    meta_base_url,
)
from strands_code_cli.model.provider_config import _validate_base_url
from strands_code_cli.model.provider_id import provider_of
from strands_code_cli.platform_io import TRUTHY, nonempty_env

logger = logging.getLogger(__name__)

BEDROCK_SETUP_POINTER = (
    "No AWS credentials found. strands-code runs its model on Amazon Bedrock.\n"
    "Set credentials via the ambient boto3 chain (env vars, ~/.aws/config, or an "
    "IAM role), or set a provider key (GOOGLE_API_KEY / GEMINI_API_KEY, "
    "ANTHROPIC_API_KEY, OPENAI_API_KEY, MODEL_API_KEY / META_API_KEY, or "
    "OPENROUTER_API_KEY with --model litellm/openrouter/<vendor>/<model>), "
    "then relaunch."
)


def _is_truthy(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in TRUTHY


def _fail_preflight(message: str) -> None:
    typer.secho(message, err=True, fg=typer.colors.RED)
    raise typer.Exit(code=2)


def _validate_google_env() -> None:
    """Reject mutually exclusive or incomplete Google Vertex configuration."""
    if not is_google_vertex_enabled():
        return
    if nonempty_env("GOOGLE_API_KEY") or nonempty_env("GEMINI_API_KEY"):
        _fail_preflight(
            "GOOGLE_GENAI_USE_VERTEXAI and GOOGLE_API_KEY / GEMINI_API_KEY are "
            "mutually exclusive; unset one before launching."
        )
    if not nonempty_env("GOOGLE_CLOUD_PROJECT"):
        _fail_preflight(
            "GOOGLE_CLOUD_PROJECT is required when GOOGLE_GENAI_USE_VERTEXAI is set "
            "(also set GOOGLE_CLOUD_LOCATION=global for Gemini 2.5/3.x models)."
        )


def _default_probe() -> None:
    """Cheap STS call over the ambient chain; never reads credentials directly."""
    import boto3
    from botocore.config import Config

    sts = boto3.client(
        "sts",
        config=Config(connect_timeout=2, read_timeout=3, retries={"max_attempts": 0}),
    )
    sts.get_caller_identity()


def _run_bedrock_probe(probe: Callable[[], None] | None) -> None:
    if _is_truthy("STRANDS_BOX") or nonempty_env("AWS_BEARER_TOKEN_BEDROCK"):
        return
    check = probe if probe is not None else _default_probe
    try:
        check()
    except typer.Exit:
        raise
    except Exception as exc:
        logger.warning("Credential preflight failed: %s", type(exc).__name__)
        _fail_preflight(BEDROCK_SETUP_POINTER)


_KNOWN_EXPLICIT_PROVIDERS = frozenset(
    {
        "bedrock",
        "bedrock-mantle",
        "google",
        "anthropic",
        "openai",
        "meta",
        "openrouter",
        "litellm",
        "ollama",
    }
)


_ENV_BASE_URL_VARS: dict[str, str] = {
    "openai": "OPENAI_BASE_URL",
    "anthropic": "ANTHROPIC_BASE_URL",
    "meta": "META_BASE_URL",
    "litellm": "LITELLM_BASE_URL",
    "openrouter": "LITELLM_BASE_URL",
}


def _env_custom_base_url(provider: str) -> str | None:
    """Return validated custom env base_url for ``provider`` (excluding default Meta URL)."""
    env_name = _ENV_BASE_URL_VARS.get(provider)
    if not env_name:
        return None
    raw = (os.environ.get(env_name) or "").strip()
    if not raw:
        return None
    try:
        _validate_base_url(raw)
    except ValueError as exc:
        _fail_preflight(f"Invalid {env_name}: {exc}")
    cleaned = raw.rstrip("/")
    if provider == "meta" and cleaned == META_DEFAULT_BASE_URL:
        return None
    return cleaned


def _validate_meta_env() -> None:
    """Fail fast with exit code 2 when META_BASE_URL is malformed."""
    try:
        meta_base_url()
    except ValueError as exc:
        _fail_preflight(f"Invalid META_BASE_URL: {exc}")


def _probe_bedrock_or_openrouter_pointer(probe: Callable[[], None] | None) -> None:
    """Allow Bedrock/Box launches when an OpenRouter/LiteLLM key is only for routing."""
    if _is_truthy("STRANDS_BOX") or nonempty_env("AWS_BEARER_TOKEN_BEDROCK"):
        return
    check = probe if probe is not None else _default_probe
    try:
        check()
        return
    except typer.Exit:
        raise
    except Exception:
        pass
    _fail_preflight(
        "OPENROUTER_API_KEY / LITELLM_API_KEY is set, but OpenRouter/LiteLLM "
        "requires an explicit model id.\n"
        "Pass --model litellm/openrouter/<vendor>/<model> "
        "(for example: --model litellm/openrouter/anthropic/claude-sonnet-4.6)."
    )


def _check_env_keyed_provider(provider: str, base_url: str | None) -> None:
    """Validate credentials or scoped custom base_url for API-keyed providers."""
    effective_url = base_url or _env_custom_base_url(provider)
    if provider in ("openai", "anthropic", "meta", "openrouter") and effective_url:
        return
    if provider == "openrouter" and _is_truthy("STRANDS_BOX"):
        return
    keys = PROVIDER_ENV_KEYS[provider]
    if not any(nonempty_env(name) for name in keys):
        _fail_preflight(f"Missing credentials for {provider}. Set {' or '.join(keys)}.")


def _check_litellm_provider(base_url: str | None) -> None:
    """Validate endpoint or API keys for LiteLLM-prefixed model specs."""
    has_key = any(nonempty_env(key) for key in LITELLM_ANY_KEYS)
    if (
        base_url
        or _env_custom_base_url("litellm")
        or _is_truthy("STRANDS_BOX")
        or has_key
    ):
        return
    _fail_preflight(
        "Missing credentials for litellm model. Set OPENROUTER_API_KEY, "
        "LITELLM_API_KEY, or the target provider's API key."
    )


def _check_explicit_provider(
    provider: str,
    base_url: str | None,
    probe: Callable[[], None] | None,
) -> None:
    if provider == "ollama":
        return
    if provider == "google":
        _validate_google_env()
        if not has_google_credentials():
            _fail_preflight(
                "Missing Google Gemini credentials. Set GOOGLE_API_KEY / "
                "GEMINI_API_KEY, or set GOOGLE_GENAI_USE_VERTEXAI=true with "
                "GOOGLE_CLOUD_PROJECT."
            )
        return
    if provider in PROVIDER_ENV_KEYS:
        _check_env_keyed_provider(provider, base_url)
        return
    if provider == "litellm":
        _check_litellm_provider(base_url)
        return
    if provider in ("bedrock", "bedrock-mantle"):
        _run_bedrock_probe(probe)
        return
    if provider not in _KNOWN_EXPLICIT_PROVIDERS:
        _fail_preflight(
            f"Unknown model provider '{provider}'. Supported providers: "
            "bedrock, bedrock-mantle, google, anthropic, openai, meta, "
            "litellm/openrouter, ollama."
        )


def preflight_credentials(
    probe: Callable[[], None] | None = None,
    *,
    model: str | None = None,
    base_url: str | None = None,
) -> str | None:
    """Validate credentials for the target provider or auto-pick from env."""
    if model is not None:
        _check_explicit_provider(
            provider_of(model, unwrap_litellm=True), base_url, probe
        )
        return None
    _validate_google_env()
    if has_google_credentials():
        return "google/gemini-3.8-flash"
    for candidate, keys in AMBIENT_DEFAULT_MODELS:
        if any(nonempty_env(name) for name in keys):
            if candidate.startswith("meta/"):
                _validate_meta_env()
            return candidate
    if nonempty_env("OPENROUTER_API_KEY") or nonempty_env("LITELLM_API_KEY"):
        _probe_bedrock_or_openrouter_pointer(probe)
        return None
    _run_bedrock_probe(probe)
    return None
