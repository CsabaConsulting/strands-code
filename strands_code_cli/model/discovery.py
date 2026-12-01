"""Multi-provider live model catalog discovery, grouping & tree shaping."""

from __future__ import annotations

import itertools
import re
from typing import Any

from strands_code_cli.model.credentials import (
    anthropic_base_url,
    meta_custom_base_url,
    openai_base_url,
)
from strands_code_cli.model.model_switch import (
    _base_key,
    _is_meta_chat_model,
    _vendor_family,
    normalize_model_ref,
    scoped_base_url,
)
from strands_code_cli.model.provider_id import provider_of
from strands_code_cli.platform_io import has_unsafe_chars

CURATED_GEMINI_MODELS: tuple[str, ...] = (
    "google/gemini-2.5-pro",
    "google/gemini-2.5-flash",
    "google/gemini-2.5-flash-lite",
    "google/gemini-3.8-flash",
    "google/gemini-4-hydrogen",
    "google/gemini-4-neon",
    "google/gemini-4-argon",
    "google/gemini-4-carbon",
)
"""Static fallback Gemini choices offered only when Google creds exist."""

CURATED_OPENAI_MODELS: tuple[str, ...] = (
    "openai/gpt-6.2-sol",
    "openai/gpt-6.2-astra",
    "openai/gpt-6.1-sol",
    "openai/gpt-6.1-terra",
    "openai/gpt-6-astra",
    "openai/gpt-5.6-luna",
    "openai/gpt-5.4",
    "openai/o3",
    "openai/o4-mini",
)
"""Static fallback OpenAI choices offered only when OpenAI creds exist."""

CURATED_ANTHROPIC_MODELS: tuple[str, ...] = (
    "anthropic/claude-opus-5-5",
    "anthropic/claude-sonnet-5-5",
    "anthropic/claude-haiku-5-5",
    "anthropic/claude-fable-5-2",
    "anthropic/claude-opus-4-6",
    "anthropic/claude-sonnet-4-6",
)
"""Static fallback Anthropic choices offered only when Anthropic creds exist."""

CURATED_META_MODELS: tuple[str, ...] = (
    "meta/muse-spark-1.3-contributor",
    "meta/muse-spark-1.3",
    "meta/muse-wonder-1.0",
    "meta/muse-ember-1.0",
)
"""Static fallback Meta Model API choices offered only when Meta creds exist."""

_OPENAI_NON_CHAT_TOKENS: tuple[str, ...] = (
    "embed",
    "rerank",
    "whisper",
    "tts",
    "audio",
    "transcribe",
    "realtime",
    "dall-e",
    "gpt-image",
    "sora",
    "moderation",
    "davinci",
    "babbage",
    "omni-",
    "instruct",
    "diarize",
)

_CUSTOM_OPENAI_NON_CHAT_TOKENS: tuple[str, ...] = tuple(
    tok for tok in _OPENAI_NON_CHAT_TOKENS if tok != "instruct"
)

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")


def _looks_non_chat(name: str) -> bool:
    """Name backstop for models whose modalities still read TEXT/TEXT.

    Catches rerankers (``cohere.rerank-*``, ``amazon.rerank-*``) and any
    embedding id the modality filter misses. Case-insensitive substring
    match — ids are vendor-controlled, so keep the patterns tight.
    """
    lowered = name.lower()
    return "embed" in lowered or "rerank" in lowered


def _is_chat_model(entry: dict[str, Any]) -> bool:
    """True when a foundation-model summary looks usable for chat turns.

    Requires TEXT in input *and* output modalities (drops embedding, image,
    and audio-only models) plus the rerank/embed name backstop. Missing
    modality keys fail open — never hide a usable model on absent data.
    """
    model_id = entry.get("modelId")
    if isinstance(model_id, str) and _looks_non_chat(model_id):
        return False
    input_mod = entry.get("inputModalities")
    if isinstance(input_mod, list) and "TEXT" not in input_mod:
        return False
    output_mod = entry.get("outputModalities")
    if isinstance(output_mod, list) and "TEXT" not in output_mod:
        return False
    return True


def _profile_model_ids(entry: dict[str, Any]) -> list[str]:
    """Model ids referenced by an inference-profile summary (best effort)."""
    ids: list[str] = []
    models = entry.get("models")
    if not isinstance(models, list):
        return ids
    for model in models:
        if not isinstance(model, dict):
            continue
        arn = model.get("modelArn")
        if not isinstance(arn, str):
            continue
        marker = "foundation-model/"
        ids.append(arn.split(marker, 1)[1] if marker in arn else arn)
    return ids


def _append_bedrock_profiles(
    client: Any, options: list[str], non_chat_ids: set[str]
) -> None:
    """Append chat-capable Bedrock inference profile ARNs fail-soft."""
    try:
        profiles = client.list_inference_profiles().get("inferenceProfileSummaries", [])
    except Exception:
        return  # profiles are additive; foundation models still count as online
    for entry in profiles:
        arn = entry.get("inferenceProfileArn")
        if not isinstance(arn, str) or not arn.strip() or has_unsafe_chars(arn):
            continue
        refs = _profile_model_ids(entry)
        if refs and all(ref in non_chat_ids or _looks_non_chat(ref) for ref in refs):
            continue  # every referenced model is known non-chat
        options.append(arn)


def _discover_bedrock_models(region: str | None) -> tuple[list[str], bool]:
    """List live Bedrock ON_DEMAND chat models + inference profiles fail-soft."""
    try:
        import boto3  # lazy: AWS-optional, never a hard dependency

        client_kwargs: dict[str, Any] = {}
        if region is not None:
            client_kwargs["region_name"] = region
        try:
            from botocore.config import Config

            client_kwargs["config"] = Config(
                connect_timeout=5, read_timeout=5, retries={"max_attempts": 0}
            )
        except ImportError:
            pass
        client = boto3.client("bedrock", **client_kwargs)
        summaries = client.list_foundation_models().get("modelSummaries", [])
        options: list[str] = []
        non_chat_ids: set[str] = set()
        for entry in summaries:
            model_id = entry.get("modelId")
            if (
                not isinstance(model_id, str)
                or not model_id.strip()
                or has_unsafe_chars(model_id)
            ):
                continue
            if _is_chat_model(entry):
                if "ON_DEMAND" in entry.get("inferenceTypesSupported", []):
                    options.append(model_id)
            else:
                # Denylist learns every non-chat model, including profile-only
                # ones, so their inference profiles drop instead of leaking.
                non_chat_ids.add(model_id)
        _append_bedrock_profiles(client, options, non_chat_ids)
        return (list(dict.fromkeys(options)), True)
    except Exception:
        return ([], False)


def _google_supports_generate_content(entry: Any) -> bool:
    """Return True unless Google metadata explicitly excludes generateContent."""
    actions = getattr(entry, "supported_actions", None)
    if actions is None:
        actions = getattr(entry, "supported_generation_methods", None)
    if actions is None:
        return True
    action_list = list(actions)
    return not action_list or "generateContent" in action_list


def _is_google_chat_model(entry: Any) -> str | None:
    """Return short Gemini model id when usable for chat turns, else None."""
    raw = getattr(entry, "name", None)
    if not isinstance(raw, str):
        return None
    short = (
        raw.split("/models/", 1)[1]
        if "/models/" in raw
        else raw.removeprefix("models/")
    ).strip()
    if (
        not short
        or has_unsafe_chars(short)
        or not short.lower().startswith("gemini-")
        or _looks_non_chat(short)
        or not _google_supports_generate_content(entry)
    ):
        return None
    return short


def _google_discovery_client_kwargs(genai_mod: Any) -> dict[str, Any]:
    """Build bounded-timeout, zero-retry kwargs for ``genai.Client``."""
    types_mod = getattr(genai_mod, "types", None)
    http_cls = getattr(types_mod, "HttpOptions", None) if types_mod else None
    retry_cls = getattr(types_mod, "HttpRetryOptions", None) if types_mod else None
    retry_val: Any = {"attempts": 1}
    if callable(retry_cls):
        try:
            retry_val = retry_cls(attempts=1)
        except Exception:
            pass
    if callable(http_cls):
        try:
            return {"http_options": http_cls(timeout=5_000, retry_options=retry_val)}
        except Exception:
            pass
    return {"http_options": {"timeout": 5_000, "retry_options": retry_val}}


def _discover_google_models() -> tuple[list[str], bool]:
    """List live Gemini chat models when Google credentials exist."""
    from strands_code_cli.model.credentials import has_google_credentials

    if not has_google_credentials():
        return ([], False)
    try:
        from google import genai  # lazy: optional [gemini] extra

        try:
            client = genai.Client(**_google_discovery_client_kwargs(genai))
        except TypeError:
            client = genai.Client()
        found = [
            f"google/{short}"
            for entry in itertools.islice(client.models.list(), 500)
            if (short := _is_google_chat_model(entry)) is not None
        ]
        deduped = list(dict.fromkeys(found))
        if deduped:
            return (deduped, True)
    except Exception:
        pass
    return (list(CURATED_GEMINI_MODELS), False)


def _is_openai_chat_model(model_id: str) -> bool:
    """True for Responses-capable OpenAI chat/reasoning model ids."""
    if not isinstance(model_id, str):
        return False
    stripped = model_id.strip()
    if not stripped or has_unsafe_chars(stripped):
        return False
    lowered = stripped.lower()
    if any(token in lowered for token in _OPENAI_NON_CHAT_TOKENS):
        return False
    return lowered in ("o1", "o3") or lowered.startswith(
        ("gpt-", "chatgpt-", "o1-", "o3-", "o4-")
    )


def _is_custom_openai_model(model_id: object) -> bool:
    """True for safe, non-embedding chat ids on custom OpenAI-compatible endpoints."""
    if not isinstance(model_id, str):
        return False
    cleaned = model_id.strip()
    if not cleaned or has_unsafe_chars(cleaned):
        return False
    lowered = cleaned.lower()
    return not any(tok in lowered for tok in _CUSTOM_OPENAI_NON_CHAT_TOKENS)


def _env_discovery_base_url(provider: str) -> str | None:
    """Return validated env custom endpoint base URL for ``provider``, or None."""
    getter = {
        "openai": openai_base_url,
        "anthropic": anthropic_base_url,
        "meta": meta_custom_base_url,
    }.get(provider)
    if getter is None:
        return None
    try:
        return getter()
    except ValueError:
        return None


def _scoped_discovery_base_url(provider: str) -> str | None:
    """Return persisted or env custom endpoint base URL scoped to ``provider``."""
    from strands_code_cli.model.provider_config import ProviderConfig

    try:
        cfg = ProviderConfig.load()
        if cfg.base_url:
            owner = (
                provider_of(normalize_model_ref(cfg.model), unwrap_litellm=True)
                if cfg.model
                else None
            )
            scoped = scoped_base_url(cfg.base_url, owner, f"{provider}/_")
            if scoped:
                return scoped.rstrip("/")
    except ValueError:
        pass
    return _env_discovery_base_url(provider)


def _discover_openai_models() -> tuple[list[str], bool]:
    """List live OpenAI chat/reasoning models when OpenAI credentials exist."""
    from strands_code_cli.model.credentials import has_openai_credentials

    has_creds = has_openai_credentials()
    custom_url = _scoped_discovery_base_url("openai")
    if not has_creds and not custom_url:
        return ([], False)
    try:
        import openai  # lazy: optional [openai] extra

        client_kw: dict[str, Any] = {"timeout": 5.0, "max_retries": 0}
        if custom_url:
            client_kw["base_url"] = custom_url
            if not has_creds:
                client_kw["api_key"] = "not-required"
        client = openai.OpenAI(**client_kw)
        matcher = _is_custom_openai_model if custom_url else _is_openai_chat_model
        found = [
            f"openai/{item.id.strip()}"
            for item in client.models.list()
            if matcher(getattr(item, "id", ""))
        ]
        deduped = list(dict.fromkeys(found))
        if deduped:
            return (deduped, True)
    except Exception:
        pass
    return (list(CURATED_OPENAI_MODELS), False)


def _serialize_capabilities(raw_caps: Any) -> dict[str, Any] | None:
    """Convert Pydantic or dict capabilities to JSON-safe dict."""
    if isinstance(raw_caps, dict):
        return dict(raw_caps)
    dump = getattr(raw_caps, "model_dump", None)
    if callable(dump):
        try:
            dumped = dump(mode="json")
            return dumped if isinstance(dumped, dict) else None
        except Exception:
            return None
    return None


def _extract_anthropic_model_meta(item: Any) -> dict[str, Any] | None:
    """Extract JSON-safe Anthropic /v1/models metadata from one SDK item."""
    raw_id = getattr(item, "id", None)
    if not isinstance(raw_id, str):
        return None
    stripped = raw_id.strip()
    if not stripped or has_unsafe_chars(stripped):
        return None
    meta: dict[str, Any] = {"id": stripped}
    for field in ("max_input_tokens", "max_tokens", "line"):
        val = getattr(item, field, None)
        if val is not None:
            meta[field] = val
    caps = _serialize_capabilities(getattr(item, "capabilities", None))
    if caps is not None:
        meta["capabilities"] = caps
    retires = getattr(item, "retires_at", None)
    if hasattr(retires, "isoformat"):
        meta["retires_at"] = retires.isoformat()
    elif isinstance(retires, str) and retires.strip():
        meta["retires_at"] = retires.strip()
    return meta


def _discover_anthropic_models() -> tuple[list[str], bool]:
    """List live Anthropic models (caching metadata for 24h) when keyed."""
    from strands_code_cli.model.credentials import has_anthropic_credentials

    has_creds = has_anthropic_credentials()
    custom_url = _scoped_discovery_base_url("anthropic")
    if not has_creds and not custom_url:
        return ([], False)
    try:
        import anthropic  # lazy: optional [anthropic] extra

        import strands_code_cli.cost.live_pricing as live_pricing

        client_kw: dict[str, Any] = {"timeout": 5.0, "max_retries": 0}
        if custom_url:
            client_kw["base_url"] = custom_url
            if not has_creds:
                client_kw["api_key"] = "not-required"
        client = anthropic.Anthropic(**client_kw)
        metas: list[dict[str, Any]] = []
        found: list[str] = []
        for item in client.models.list():
            meta = _extract_anthropic_model_meta(item)
            if meta is None:
                continue
            metas.append(meta)
            found.append(f"anthropic/{meta['id']}")
        deduped = list(dict.fromkeys(found))
        if deduped:
            live_pricing.store_anthropic_models(metas)
            return (deduped, True)
    except Exception:
        pass
    return (list(CURATED_ANTHROPIC_MODELS), False)


def _meta_openai_client_args(
    endpoint: str,
    api_key: str | None,
    *,
    has_explicit_base_url: bool = False,
    openai_mod: Any = None,
) -> dict[str, Any]:
    """Build isolated OpenAI client args that block OPENAI_* env fallbacks."""
    effective_key = (
        api_key if api_key else ("not-required" if has_explicit_base_url else "")
    )
    args: dict[str, Any] = {
        "base_url": endpoint,
        "api_key": effective_key,
        "admin_api_key": "",
        "organization": "",
        "project": "",
        "webhook_secret": "",
    }
    omit = getattr(openai_mod, "omit", None)
    if omit is not None:
        args["default_headers"] = {
            "OpenAI-Organization": omit,
            "OpenAI-Project": omit,
        }
    return args


def _discover_meta_models() -> tuple[list[str], bool]:
    """List live Meta Muse models from api.meta.ai/v1 when Meta credentials exist."""
    from strands_code_cli.model.credentials import (
        has_meta_credentials,
        meta_api_key,
        meta_base_url,
    )

    has_creds = has_meta_credentials()
    custom_url = _scoped_discovery_base_url("meta")
    if not has_creds and not custom_url:
        return ([], False)
    try:
        import openai  # lazy: optional [meta] / [openai] extra

        endpoint = custom_url or meta_base_url()
        client = openai.OpenAI(
            **_meta_openai_client_args(
                endpoint,
                meta_api_key(),
                has_explicit_base_url=custom_url is not None,
                openai_mod=openai,
            ),
            timeout=5.0,
            max_retries=0,
        )
        found = [
            f"meta/{item.id.strip()}"
            for item in client.models.list()
            if _is_meta_chat_model(getattr(item, "id", ""))
        ]
        deduped = list(dict.fromkeys(found))
        if deduped:
            return (deduped, True)
    except Exception:
        pass
    return (list(CURATED_META_MODELS), False)


def discover_models(
    region: str | None = None, configured: list[str] | None = None
) -> tuple[list[str], bool]:
    """List available chat model ids across configured/credentialed providers.

    Lazy imports keep AWS, Google, OpenAI, Anthropic, and Meta SDKs optional.
    Credentialed providers query live catalogs (or curated fallbacks
    offline); unkeyed providers never clutter another provider's picker.

    Args:
        region: Bedrock region (None -> boto3 default chain).
        configured: Model strings to offer when discovery is offline.

    Returns:
        ``(options, offline)`` where offline is True when no live catalog
        call succeeded.
    """
    bedrock_opts, bedrock_online = _discover_bedrock_models(region)
    google_opts, google_online = _discover_google_models()
    openai_opts, openai_online = _discover_openai_models()
    anthropic_opts, anthropic_online = _discover_anthropic_models()
    meta_opts, meta_online = _discover_meta_models()
    keyed_opts = google_opts + openai_opts + anthropic_opts + meta_opts
    if (
        bedrock_online
        or google_online
        or openai_online
        or anthropic_online
        or meta_online
    ):
        return (list(dict.fromkeys(bedrock_opts + keyed_opts)), False)
    fallback = list(configured) if configured else []
    return (list(dict.fromkeys(fallback + keyed_opts)), True)


def group_models(options: list[str]) -> list[tuple[str, list[str]]]:
    """Group entries by base model id, ABC order, routes profiles-first.

    Each group is ``(base_key, routes)`` with routes deduped; profile ARNs
    sort before direct ids because Bedrock routes newer models through
    profiles (a direct id may not be invokable), making the first route the
    safest default. Order is fully deterministic.
    """
    groups: dict[str, list[str]] = {}
    for entry in options:
        groups.setdefault(_base_key(entry), []).append(entry)
    result: list[tuple[str, list[str]]] = []
    for base in sorted(groups):
        routes = sorted(groups[base], key=lambda r: (not r.startswith("arn:"), r))
        result.append((base, list(dict.fromkeys(routes))))
    return result


def route_label(route: str) -> str:
    """Short picker label for a route; the value stays the verbatim string.

    ``arn:aws:bedrock:us-west-2:123:inference-profile/global.foo`` becomes
    ``profile global.foo (us-west-2)``. Cached Anthropic retirements
    append `` (retires YYYY-MM-DD)``. Non-ARN entries otherwise display
    verbatim.
    """
    if route.startswith("arn:"):
        parts = route.split(":")
        region = parts[3] if len(parts) > 4 else "?"
        return f"profile {route.rsplit('/', 1)[-1]} ({region})"
    try:
        import strands_code_cli.cost.live_pricing as live_pricing

        entry = live_pricing.anthropic_model_entry(route)
        retires = entry.get("retires_at") if entry else None
        if isinstance(retires, str):
            match = _ISO_DATE_RE.match(retires.strip())
            if match is not None:
                return f"{route} (retires {match.group(0)})"
    except Exception:
        pass
    return route


def build_model_tree(
    options: list[str],
) -> list[tuple[str, list[tuple[str, list[tuple[str, list[str]]]]]]]:
    """Nest groups as vendor -> family -> ``[(base, routes)]``, ABC everywhere.

    One cascade level per nesting depth; single-child levels auto-advance in
    the picker so shallow trees stay one step.
    """
    tree: dict[str, dict[str, list[tuple[str, list[str]]]]] = {}
    for base, routes in group_models(options):
        vendor, family = _vendor_family(base)
        tree.setdefault(vendor, {}).setdefault(family, []).append((base, routes))
    return [
        (vendor, [(family, models) for family, models in sorted(families.items())])
        for vendor, families in sorted(tree.items())
    ]
