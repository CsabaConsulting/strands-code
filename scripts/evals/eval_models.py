"""Multi-provider eval model resolution (bedrock/google/openai/anthropic/meta/litellm)."""

from __future__ import annotations

import os
import unicodedata
from typing import Any

from strands_code_cli.model.model_switch import resolve_harness_model

SUPPORTED_PROVIDER_PREFIXES: tuple[str, ...] = (
    "bedrock/",
    "google/",
    "openai/",
    "anthropic/",
    "meta/",
    "litellm/",
)


def validate_model_spec(model_ref: str | None) -> str:
    """Validate that a non-empty model spec uses an allowlisted provider prefix."""
    if not isinstance(model_ref, str) or not model_ref.strip():
        raise ValueError(
            "Model specification must be non-empty; expected prefix in "
            f"{SUPPORTED_PROVIDER_PREFIXES!r}"
        )
    normalized = model_ref.strip()
    if not any(normalized.startswith(prefix) for prefix in SUPPORTED_PROVIDER_PREFIXES):
        raise ValueError(
            f"Unsupported provider prefix in model spec; expected one of "
            f"{SUPPORTED_PROVIDER_PREFIXES!r}"
        )
    _prefix, model_id = normalized.split("/", 1)
    if not model_id or any(
        ch.isspace() or unicodedata.category(ch) in ("Cc", "Cf") for ch in model_id
    ):
        raise ValueError(
            "Model identifier after provider prefix must be non-empty and free of whitespace or control characters"
        )
    return normalized


def provider_for_model(model_ref: str) -> str:
    """Return the provider name (prefix before '/') for a validated model spec."""
    spec = validate_model_spec(model_ref)
    return spec.split("/", 1)[0]


def resolve_eval_model(
    model_ref: str | None,
    *,
    default: str | None = None,
    env_var: str | None = None,
) -> Any:
    """Resolve an eval target, judge, or attacker model without web search or caching."""
    candidate = model_ref
    if (candidate is None or not str(candidate).strip()) and env_var:
        candidate = os.environ.get(env_var)
    if candidate is None or not str(candidate).strip():
        candidate = default
    spec = validate_model_spec(candidate)
    return resolve_harness_model(spec, web_search=False, caching=False)


def resolve_eval_roles(
    *,
    target_model: str | None = None,
    judge_model: str | None = None,
    attacker_model: str | None = None,
    default_target: str | None = None,
) -> dict[str, Any]:
    """Resolve target, judge, and attacker models across the 6 supported providers."""
    target_spec = _pick_spec(
        target_model, env_var="STRANDS_EVAL_MODEL", default=default_target
    )
    judge_spec = _pick_spec(
        judge_model, env_var="STRANDS_EVAL_JUDGE_MODEL", default=target_spec
    )
    attacker_spec = _pick_spec(
        attacker_model, env_var="STRANDS_EVAL_ATTACKER_MODEL", default=judge_spec
    )
    return {
        "target_spec": target_spec,
        "judge_spec": judge_spec,
        "attacker_spec": attacker_spec,
        "target": resolve_eval_model(target_spec),
        "judge": resolve_eval_model(judge_spec),
        "attacker": resolve_eval_model(attacker_spec),
    }


def _pick_spec(explicit: str | None, *, env_var: str, default: str | None) -> str:
    candidate = explicit if explicit and explicit.strip() else os.environ.get(env_var)
    if not candidate or not candidate.strip():
        candidate = default
    return validate_model_spec(candidate)
