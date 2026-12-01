"""Harness model resolution, compatibility configuration, tool reconciliation & switching."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import strands_code_cli.cost.reported_cost as reported_cost
import strands_code_cli.model.model_switch as _model_switch
from strands_code_cli.model.credentials import (
    litellm_gateway_api_key,
    openai_base_url,
)
from strands_code_cli.model.discovery import _meta_openai_client_args
from strands_code_cli.model.model_switch import (
    _base_key,
    _has_dash_prefix,
    _is_openai_non_reasoning,
    _openai_family_tail,
    _provider_of,
    model_id_of,
    normalize_model_ref,
    scoped_base_url,
    supports_streaming_tools,
)
from strands_code_cli.platform_io import has_unsafe_chars

# Google GenAI 2.5 reasoning param (model-API key; never a spend cap).
_THINKING_LIMIT_KEY = "thinking_budget"

_META_EFFORT_LEVELS = frozenset({"minimal", "low", "medium", "high", "xhigh", "max"})


def configure_streaming_for_model(model_id: str, resolved: Any) -> Any:
    """Disable streaming on Bedrock models that reject streaming tool use (D-03)."""
    if not model_id or resolved is None:
        return resolved
    normalized = normalize_model_ref(model_id)
    if _provider_of(normalized) != "bedrock" or supports_streaming_tools(normalized):
        return resolved
    update = getattr(resolved, "update_config", None)
    if callable(update):
        try:
            update(streaming=False)
        except Exception:
            pass
    return resolved


def _read_model_config(resolved: Any) -> dict[str, Any] | None:
    """Best-effort read of the config mapping from get_config() or .config."""
    get_config = getattr(resolved, "get_config", None)
    config: Any = None
    if callable(get_config):
        try:
            config = get_config()
        except Exception:
            config = None
    if not isinstance(config, dict):
        config = getattr(resolved, "config", None)
    return config if isinstance(config, dict) else None


def _gemini_25_updates(config: dict[str, Any]) -> dict[str, Any]:
    """Build Gemini 2.5 compatibility config updates from current config."""
    updates: dict[str, Any] = {}
    params = config.get("params")
    if isinstance(params, dict):
        thinking = params.get("thinking_config")
        if isinstance(thinking, dict) and "thinking_level" in thinking:
            updated_thinking = dict(thinking)
            level = updated_thinking.pop("thinking_level")
            if _THINKING_LIMIT_KEY not in updated_thinking:
                low = str(level).strip().lower() if level is not None else ""
                updated_thinking[_THINKING_LIMIT_KEY] = (
                    0 if low in ("off", "none") else -1
                )
            updated_params = dict(params)
            updated_params["thinking_config"] = updated_thinking
            updates["params"] = updated_params
    if config.get("gemini_tools"):
        # Gemini 2.5 rejects combining built-in GoogleSearch with function_declarations.
        updates["gemini_tools"] = []
    return updates


def _is_gemini_25_model(model_id: str) -> bool:
    """True when ``model_id`` targets Google Gemini 2.5 (needs compatibility overrides)."""
    normalized = normalize_model_ref(model_id)
    is_google = _provider_of(normalized) == "google" or (
        "/" not in normalized and not normalized.startswith("arn:")
    )
    if not is_google:
        return False
    base_name = _base_key(normalized).lower().removeprefix("models/")
    return base_name.startswith("gemini-2.5")


def configure_gemini_for_model(model_id: str, resolved: Any) -> Any:
    """Apply Gemini 2.5 compatibility adjustments (thinking_config & gemini_tools).

    ``strands_harness.models._gemini()`` emits Gemini-3 ``thinking_level`` and
    built-in ``gemini_tools=[GoogleSearch()]`` unconditionally; Gemini 2.5
    rejects both when paired with tool declarations. Leaves Gemini 3+ and 4+
    untouched.
    """
    if not model_id or resolved is None or not _is_gemini_25_model(model_id):
        return resolved
    config = _read_model_config(resolved)
    if config is None:
        return resolved
    updates = _gemini_25_updates(config)
    if not updates:
        return resolved
    update = getattr(resolved, "update_config", None)
    if callable(update):
        try:
            update(**updates)
        except Exception:
            pass
    return resolved


_OPENAI_PREFIX_EFFORT_SPECS: tuple[
    tuple[tuple[str, ...], tuple[tuple[str, ...], bool]], ...
] = (
    (("gpt-oss",), (("low", "medium", "high"), False)),
    (("o1", "o3", "o4"), (("low", "medium", "high"), False)),
    (("gpt-5.1",), (("none", "low", "medium", "high"), True)),
    (
        ("gpt-5.2", "gpt-5.4", "gpt-5.5"),
        (("none", "low", "medium", "high", "xhigh"), True),
    ),
)


def _openai_special_effort_spec(base_key: str) -> tuple[tuple[str, ...], bool] | None:
    """Resolve ``-pro`` and ``-codex`` OpenAI reasoning suffixes before prefix lookup."""
    if base_key.endswith("-pro") or "-pro-" in base_key:
        if base_key.startswith(("gpt-5.2", "gpt-5.4", "gpt-5.5")):
            return (("medium", "high", "xhigh"), False)
        return (("medium", "high"), False)
    if "-codex" in base_key:
        if base_key.startswith(("gpt-5.2", "gpt-5.3", "gpt-5.4", "gpt-5.5")):
            return (("low", "medium", "high", "xhigh"), False)
        return (("low", "medium", "high"), False)
    return None


def _openai_effort_spec(base_key: str) -> tuple[tuple[str, ...], bool] | None:
    """Return ``(supported_levels, supports_none)`` for OpenAI reasoning tails."""
    special = _openai_special_effort_spec(base_key)
    if special is not None:
        return special
    for prefixes, spec in _OPENAI_PREFIX_EFFORT_SPECS:
        if prefixes == ("o1", "o3", "o4"):
            if _has_dash_prefix(base_key, ("o1", "o3")) or base_key.startswith("o4-"):
                return spec
        elif _has_dash_prefix(base_key, prefixes):
            return spec
    if base_key == "gpt-5" or base_key.startswith(("gpt-5-", "gpt-5.0")):
        return (("minimal", "low", "medium", "high"), False)
    if base_key.startswith(("gpt-6-astra", "gpt-6.1-sol", "gpt-6.2-")):
        return (("low", "medium", "high", "xhigh"), False)
    return None


def openai_supported_efforts(model_id: str) -> tuple[str, ...] | None:
    """Return supported effort tuple for ``openai/`` or ``bedrock-mantle/openai.*`` models."""
    tail = _openai_family_tail(normalize_model_ref(model_id))
    if tail is None:
        return None
    if _is_openai_non_reasoning(tail):
        return ()
    spec = _openai_effort_spec(tail)
    return spec[0] if spec is not None else None


def _fallback_openai_effort(low: str) -> str | None:
    """Normalize effort when a model family has no explicit capability table entry."""
    if low in ("none", "off"):
        return ""
    if low == "max":
        return "high"
    return None


def _remap_openai_effort(
    low: str, levels: tuple[str, ...], supports_none: bool
) -> str | None:
    """Clamp ``low`` onto the nearest supported OpenAI effort level, or '' to strip."""
    if low == "off":
        return "none" if supports_none else ""
    if low == "none":
        return None if supports_none else ""
    if low in levels:
        return None
    fallback_map = {
        "max": "xhigh" if "xhigh" in levels else "high",
        "xhigh": "high",
        "minimal": "low" if "low" in levels else "medium",
        "low": "medium" if "low" not in levels else None,
    }
    return fallback_map.get(low)


def _target_openai_effort(base_key: str, effort: str) -> str | None:
    """Return normalized effort for OpenAI model family, or '' to strip, None if unchanged."""
    low = effort.strip().lower()
    spec = _openai_effort_spec(base_key)
    if spec is None:
        return _fallback_openai_effort(low)
    return _remap_openai_effort(low, *spec)


def _openai_reasoning_params(
    base_key: str, params: dict[str, Any]
) -> dict[str, Any] | None:
    """Build updated ``params`` without mutating shared dicts in place."""
    reasoning = params.get("reasoning")
    if not isinstance(reasoning, dict):
        return None
    if _is_openai_non_reasoning(base_key):
        return {k: v for k, v in params.items() if k != "reasoning"}
    effort = reasoning.get("effort")
    if not isinstance(effort, str):
        return None
    mapped = _target_openai_effort(base_key, effort)
    if mapped is None:
        return None
    if mapped == "":
        return {k: v for k, v in params.items() if k != "reasoning"}
    return {**params, "reasoning": {**reasoning, "effort": mapped}}


def configure_openai_for_model(model_id: str, resolved: Any) -> Any:
    """Apply OpenAI compatibility guards for non-reasoning and effort-subset models.

    # Upstream: strands-agents/harness-sdk#6522 (PR #6525) — retire openai/ portion once released
    Covers both ``openai/<model>`` and ``bedrock-mantle/openai.<model>`` while
    leaving non-OpenAI Mantle models (e.g. ``bedrock-mantle/google.gemma-4-*``)
    untouched.
    """
    if not model_id or resolved is None:
        return resolved
    base_key = _openai_family_tail(normalize_model_ref(model_id))
    if base_key is None:
        return resolved
    config = _read_model_config(resolved)
    params = config.get("params") if config is not None else None
    if not isinstance(params, dict):
        return resolved
    updated_params = _openai_reasoning_params(base_key, params)
    if updated_params is None:
        return resolved
    update = getattr(resolved, "update_config", None)
    if callable(update):
        try:
            update(params=updated_params)
        except Exception:
            pass
    return resolved


def _normalize_meta_effort(effort: str | None) -> str | None:
    """Map harness effort onto api.meta.ai/v1 supported values (None omits reasoning)."""
    if effort is None:
        return "high"
    low = effort.strip().lower()
    if low == "auto":
        return "high"
    if low in ("none", "off"):
        return None
    return low if low in _META_EFFORT_LEVELS else "high"


def _meta_model_info() -> Any:
    """ModelInfo with automatic caching and 1M Muse window (no cache_points)."""
    from strands.models._model_info import ModelCapabilities, ModelInfo, ModelLimits

    return ModelInfo(
        capabilities=ModelCapabilities(prompt_caching="auto"),
        limits=ModelLimits(
            context_window=1_048_576,
            max_output_tokens=131_072,
        ),
    )


def build_meta_model(
    model_ref: str,
    *,
    effort: str | None = None,
    web_search: bool = True,
    caching: bool = True,
    base_url: str | None = None,
) -> Any:
    """Build a retireable OpenAIResponsesModel targeting Meta Model API."""
    import openai  # lazy: optional [meta] / [openai] extra
    from strands.models import CacheConfig
    from strands.models.openai_responses import OpenAIResponsesModel

    from strands_code_cli.model.credentials import meta_api_key, meta_base_url
    from strands_code_cli.model.provider_config import _validate_base_url

    normalized = normalize_model_ref(model_ref)
    provider, _, tail = normalized.partition("/")
    if provider.lower() != "meta" or not tail.strip():
        raise ValueError(f"Expected meta/<model>, got {model_ref!r}")
    tail = tail.strip()
    if has_unsafe_chars(tail):
        raise ValueError(f"Invalid Meta model id {model_ref!r}")
    if base_url is not None:
        _validate_base_url(base_url)
        endpoint = base_url.rstrip("/")
    else:
        endpoint = meta_base_url()
    client_args = _meta_openai_client_args(
        endpoint,
        meta_api_key(),
        has_explicit_base_url=base_url is not None,
        openai_mod=openai,
    )
    params: dict[str, Any] = {}
    mapped_effort = _normalize_meta_effort(effort)
    if mapped_effort is not None:
        params["reasoning"] = {"effort": mapped_effort}
    if web_search:
        params["tools"] = [{"type": "web_search"}]
    extra: dict[str, Any] = {"model_info": _meta_model_info()}
    if caching:
        # Use CacheConfig() without strategy='auto' to avoid UserWarning when prompt_caching='auto'.
        extra["cache_config"] = CacheConfig()
    if params:
        extra["params"] = params
    resolved = OpenAIResponsesModel(client_args=client_args, model_id=tail, **extra)
    resolved._strands_model_ref = f"meta/{tail}"
    return resolved


def _has_openai_family_creds(provider: str) -> bool:
    """Return credential presence for custom-endpoint client_args fallback."""
    from strands_code_cli.model.credentials import (
        has_litellm_credentials,
        has_openai_credentials,
    )

    if provider == "openai":
        return has_openai_credentials()
    if provider == "litellm":
        return has_litellm_credentials()
    return True


def _litellm_client_api_key(model_ref: str) -> str:
    """Return provider-scoped gateway key for ``litellm/``, or ``'not-required'``."""
    return litellm_gateway_api_key(model_ref) or "not-required"


def effective_api_mode_for(
    model_ref: str, *, base_url: str | None, api_mode: str | None
) -> str | None:
    """Return ``api_mode`` when scoped ``base_url`` or ``OPENAI_BASE_URL`` applies."""
    if not api_mode:
        return None
    if base_url is not None:
        return api_mode
    if model_ref and _provider_of(normalize_model_ref(model_ref)) == "openai":
        try:
            if openai_base_url():
                return api_mode
        except ValueError:
            return None
    return None


def _default_endpoint_api_key(
    provider: str, resolved: Any, model_ref: str
) -> str | None:
    """Return fallback ``client_args['api_key']`` when endpoint lacks an explicit key."""
    if provider == "litellm":
        ref = (
            getattr(resolved, "_strands_model_ref", "")
            or model_ref
            or getattr(resolved, "model_id", "")
        )
        return _litellm_client_api_key(ref)
    if not _has_openai_family_creds(provider):
        return "not-required"
    return None


def _configure_openai_or_meta_base_url(
    provider: str, resolved: Any, cleaned: str, model_ref: str = ""
) -> None:
    if getattr(resolved, "_bedrock_mantle_config", None) is not None:
        return
    client_args = getattr(resolved, "client_args", None)
    if not isinstance(client_args, dict):
        return
    if provider == "meta" or not client_args.get("base_url"):
        client_args["base_url"] = cleaned
    if not client_args.get("api_key"):
        fallback_key = _default_endpoint_api_key(provider, resolved, model_ref)
        if fallback_key is not None:
            client_args["api_key"] = fallback_key


def _configure_anthropic_base_url(resolved: Any, cleaned: str) -> None:
    client = getattr(resolved, "client", None)
    cls_name = type(client).__name__ if client is not None else ""
    if (
        client is None
        or not hasattr(client, "base_url")
        or "Bedrock" in cls_name
        or "Vertex" in cls_name
    ):
        return
    from strands_code_cli.model.credentials import has_anthropic_credentials

    try:
        client.base_url = cleaned
        if not has_anthropic_credentials() and not getattr(client, "api_key", None):
            client.api_key = "not-required"
    except Exception:
        pass


def configure_base_url_for_model(
    model_id: str,
    resolved: Any,
    *,
    base_url: str | None = None,
) -> Any:
    """Post-apply a persisted ProviderConfig.base_url without losing harness goodies."""
    if not base_url or not model_id or resolved is None:
        return resolved
    from strands_code_cli.model.provider_config import _validate_base_url

    _validate_base_url(base_url)
    cleaned = base_url.rstrip("/")
    normalized = normalize_model_ref(model_id)
    provider = _provider_of(normalized)
    if provider in ("openai", "meta", "litellm"):
        _configure_openai_or_meta_base_url(provider, resolved, cleaned, normalized)
    elif provider == "anthropic":
        _configure_anthropic_base_url(resolved, cleaned)
    return resolved


def _build_openai_chat_model(normalized: str, base_url: str) -> Any:
    """Build legacy Chat Completions OpenAIModel for custom endpoints."""
    from strands.models.openai import OpenAIModel

    from strands_code_cli.model.provider_config import _validate_base_url

    _validate_base_url(base_url)
    client_args: dict[str, Any] = {"base_url": base_url.rstrip("/")}
    provider = _provider_of(normalized)
    if provider == "litellm":
        client_args["api_key"] = _litellm_client_api_key(normalized)
    elif not _has_openai_family_creds(provider):
        client_args["api_key"] = "not-required"
    chat_id = normalized if provider == "litellm" else normalized.split("/", 1)[1]
    resolved = OpenAIModel(model_id=chat_id, client_args=client_args)
    resolved._strands_model_ref = normalized
    return resolved


def _stamp_model_ref(model: Any, ref: str) -> Any:
    """Attach canonical non-Bedrock ``provider/name`` ref for prefix-preserving lookups."""
    if (
        model is not None
        and isinstance(ref, str)
        and ref
        and _provider_of(ref) != "bedrock"
    ):
        try:
            model._strands_model_ref = ref
        except (AttributeError, TypeError):
            pass
    return model


def _prepare_harness_effort(normalized: str, effort: str | None) -> str | None:
    """Normalize/clamp effort into a valid harness Effort before calling resolve_model()."""
    # Upstream: strands-agents/harness-sdk#6522 (PR #6525) — retire openai/ portion once released
    if effort is None:
        return None
    low = effort.strip().lower()
    if low == "none":
        low = "off"
    base_lower = _openai_family_tail(normalized)
    if base_lower is None:
        return low
    if _is_openai_non_reasoning(base_lower):
        return None
    mapped = _target_openai_effort(base_lower, low)
    if mapped in ("", "none"):
        return "off"
    return mapped or low


def _resolve_chat_endpoint_url(
    provider: str, api_mode: str | None, base_url: str | None
) -> str | None:
    """Return effective base URL when ``openai/`` (chat mode) or ``litellm/`` needs OpenAIModel."""
    eff_base_url = base_url
    if eff_base_url is None and provider == "openai" and api_mode == "chat":
        try:
            eff_base_url = openai_base_url()
        except ValueError:
            return None
    if eff_base_url and (
        provider == "litellm" or (provider == "openai" and api_mode == "chat")
    ):
        return eff_base_url
    return None


def _build_harness_kwargs(
    normalized: str,
    *,
    effort: str | None,
    web_search: bool,
    caching: bool,
) -> dict[str, Any]:
    """Assemble ``resolve_model`` keyword arguments with native search & clamped effort."""
    import strands_harness.models as harness_models
    from strands_harness.models import supports_web_search

    kwargs: dict[str, Any] = {
        "caching": bool(caching),
        "caching_explicit": not caching,
    }
    if web_search:
        try:
            has_search = bool(supports_web_search(normalized))
            kind_fn = getattr(harness_models, "_web_search_kind", None)
            if has_search and (
                not callable(kind_fn) or kind_fn(normalized) == "native"
            ):
                kwargs["web_search"] = True
        except Exception:
            pass
    effective_effort = _prepare_harness_effort(normalized, effort)
    if effective_effort is not None:
        kwargs["effort"] = effective_effort
    return kwargs


def resolve_harness_model(
    model_ref: str,
    default: str | None = None,
    *,
    effort: str | None = None,
    base_url: str | None = None,
    web_search: bool = True,
    caching: bool = True,
    api_mode: str | None = None,
) -> Any:
    """Resolve a model preserving harness caching, web_search, and post-applied base_url."""
    from strands_harness.models import resolve_model

    normalized = normalize_model_ref(model_ref)
    provider = _provider_of(normalized)
    if provider == "meta" and not _model_switch.upstream_supports_meta():
        meta_model = build_meta_model(
            normalized,
            effort=effort,
            base_url=base_url,
            web_search=web_search,
            caching=caching,
        )
        return _stamp_model_ref(meta_model, normalized)
    chat_url = _resolve_chat_endpoint_url(provider, api_mode, base_url)
    if chat_url is not None:
        return _stamp_model_ref(
            _build_openai_chat_model(normalized, chat_url), normalized
        )
    kwargs = _build_harness_kwargs(
        normalized, effort=effort, web_search=web_search, caching=caching
    )
    model = resolve_model(normalized, default or normalized, **kwargs)
    model = reported_cost.wrap_for_openrouter(normalized, model)
    model = configure_streaming_for_model(normalized, model)
    model = configure_gemini_for_model(normalized, model)
    model = configure_openai_for_model(normalized, model)
    model = configure_base_url_for_model(normalized, model, base_url=base_url)
    return _stamp_model_ref(model, normalized)


def _target_web_search_kind(normalized: str) -> str | None:
    """Return ``'native'``, ``'agentcore'``, or None for ``normalized`` model ref."""
    try:
        from strands_harness.models import _web_search_kind

        if (
            _provider_of(normalized) == "meta"
            and not _model_switch.upstream_supports_meta()
        ):
            return "native"
        return _web_search_kind(normalized)
    except Exception:
        return "native" if _provider_of(normalized) == "meta" else None


def _reconcile_web_search_tool(agent: Any, normalized: str) -> None:
    """Prevent duplicate/stale AgentCore web_search vs native search on switch."""
    reg_obj = getattr(agent, "tool_registry", None)
    reg = getattr(reg_obj, "registry", None)
    if not isinstance(reg, dict):
        return
    target_kind = _target_web_search_kind(normalized)
    dyn = getattr(reg_obj, "dynamic_tools", None)
    if target_kind == "native" and "web_search" in reg:
        if getattr(agent, "_stashed_web_search_tool", None) is None:
            agent._stashed_web_search_tool = reg["web_search"]
        reg.pop("web_search", None)
        if isinstance(dyn, dict):
            dyn.pop("web_search", None)
    elif target_kind == "agentcore" and "web_search" not in reg:
        stashed = getattr(agent, "_stashed_web_search_tool", None)
        if stashed is not None:
            reg["web_search"] = stashed


def _web_search_unsupported(model: Any) -> bool:
    """True when ``create_harness`` rejects ``web_search=True`` for ``model``."""
    from strands.models import Model, ModelRouter

    if isinstance(model, (Model, ModelRouter)):
        return True
    try:
        from strands_harness.models import _web_search_kind

        return _web_search_kind(model) is None
    except Exception:
        return False


def _custom_web_fetch_endpoint(
    normalized: str,
    provider: str,
    base_url: str | None,
    base_url_provider: str | None,
    api_mode: str | None,
) -> tuple[bool, str | None]:
    """Return ``(needed, scoped_url)`` for dedicated ``web_fetch`` summarization."""
    scoped = scoped_base_url(base_url, base_url_provider, normalized)
    if scoped is None and provider == "openai" and api_mode == "chat":
        try:
            scoped = openai_base_url()
        except ValueError:
            scoped = None
    needed = provider == "meta" or (
        scoped is not None and provider in ("openai", "anthropic", "litellm")
    )
    return (needed, scoped)


def _custom_web_fetch_model(
    target_model: Any,
    *,
    base_url: str | None = None,
    base_url_provider: str | None = None,
    api_mode: str | None = None,
) -> Any | None:
    """Resolve a dedicated ``web_fetch`` summarizer for Meta or custom-URL targets."""
    target_ref = (
        target_model
        if isinstance(target_model, str)
        else getattr(target_model, "_strands_model_ref", None)
    )
    if not isinstance(target_ref, str) or not target_ref:
        return None
    normalized = normalize_model_ref(target_ref)
    provider = _provider_of(normalized)
    needed, scoped = _custom_web_fetch_endpoint(
        normalized, provider, base_url, base_url_provider, api_mode
    )
    if not needed:
        return None
    try:
        wf_model = resolve_harness_model(
            normalized,
            effort="off",
            base_url=scoped,
            api_mode=api_mode if scoped is not None else None,
            web_search=False,
            caching=False,
        )
    except Exception:
        return None
    return None if isinstance(wf_model, str) else wf_model


def _strip_web_fetch_model(wf_raw: Any) -> dict[str, Any]:
    """Return copy of ``wf_raw`` mapping without any stale ``model`` override."""
    if not isinstance(wf_raw, Mapping):
        return {}
    return {k: v for k, v in wf_raw.items() if k != "model"}


def _reconcile_web_fetch_entry(
    updated: dict[str, Any],
    target_model: Any,
    *,
    base_url: str | None,
    base_url_provider: str | None,
    api_mode: str | None,
) -> None:
    """Attach or clear custom ``web_fetch.model`` entry on ``updated``."""
    wf_raw = updated.get("web_fetch")
    if wf_raw is False or (wf_raw is None and updated.get("*", True) is False):
        return
    wf_cfg = _strip_web_fetch_model(wf_raw)
    custom_wf = _custom_web_fetch_model(
        target_model,
        base_url=base_url,
        base_url_provider=base_url_provider,
        api_mode=api_mode,
    )
    if custom_wf is not None:
        updated["web_fetch"] = {**wf_cfg, "model": custom_wf}
    elif isinstance(wf_raw, Mapping) and "model" in wf_raw:
        updated["web_fetch"] = wf_cfg or True


def reconcile_delegate_builtin_tools(
    builtin_tools: Any,
    target_model: Any,
    *,
    base_url: str | None = None,
    base_url_provider: str | None = None,
    api_mode: str | None = None,
) -> Any:
    """Copy ``builtin_tools`` and reconcile ``web_search`` / ``web_fetch`` for target model."""
    if not isinstance(builtin_tools, Mapping):
        return builtin_tools
    updated = dict(builtin_tools)
    if updated.get("web_search") is True and _web_search_unsupported(target_model):
        updated["web_search"] = False
    _reconcile_web_fetch_entry(
        updated,
        target_model,
        base_url=base_url,
        base_url_provider=base_url_provider,
        api_mode=api_mode,
    )
    return updated


def apply_switch(
    agent: Any,
    new_string: str,
    default: str | None = None,
    *,
    effort: str | None = None,
    base_url: str | None = None,
    api_mode: str | None = None,
) -> tuple[Any, str]:
    """Resolve and in-place swap the agent's model (tracer-winning seam).

    Assigns ``agent.model`` directly; history stays in place (the caller runs
    :func:`convert_history` or compaction first). Unknown providers raise
    ValueError listing supported providers (resolve_model contract).

    Args:
        agent: Live session agent.
        new_string: ``"provider/name"`` selection (bare Bedrock ids allowed).
        default: Default model string when selection is empty.
        effort: Routed thinking level, forwarded to ``resolve_model``
            only when not None.
        base_url: Optional custom endpoint host override; defaults to
            ``getattr(agent, "_base_url", None)``.
        api_mode: Optional OpenAI endpoint mode override (``responses|chat``);
            defaults to ``getattr(agent, "_api_mode", None)`` when ``base_url``
            applies.

    Returns:
        ``(model, resolved_id)`` for replies and persistence.
    """
    normalized = normalize_model_ref(new_string)
    effective_base_url = (
        base_url
        if base_url is not None
        else scoped_base_url(
            getattr(agent, "_base_url", None),
            getattr(agent, "_base_url_provider", None),
            normalized,
        )
    )
    effective_api_mode = effective_api_mode_for(
        normalized,
        base_url=effective_base_url,
        api_mode=api_mode
        if api_mode is not None
        else getattr(agent, "_api_mode", None),
    )
    model = resolve_harness_model(
        normalized,
        default,
        effort=effort,
        base_url=effective_base_url,
        api_mode=effective_api_mode,
    )
    agent.model = model
    _reconcile_web_search_tool(agent, normalized)
    return (model, model_id_of(model, normalized))
