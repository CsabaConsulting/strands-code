"""Live price/window layers over the static almanac (MODEL-02).

Resolution is display-only and every layer fails soft to the next:

prices
    Bedrock Price List (24h disk cache, standard on-demand tier only)
    -> OpenRouter ``/models`` (24h disk cache, openrouter-routed ids only)
    -> LiteLLM bundled ``model_cost`` (when installed)
    -> static ``MODEL_PRICING``
windows
    OpenRouter ``context_length`` -> LiteLLM ``max_input_tokens``
    -> static ``MODEL_LIMITS`` (no AWS API exposes windows)

Nothing here ever raises to a caller: any failure (no boto3, no creds,
denied, unreachable, corrupt cache) yields None and the next layer is
tried. ``STRANDS_CODE_NO_LIVE_PRICING=1`` forces static-only resolution
(tests set this; see tests/conftest.py).
"""

from __future__ import annotations

import json
import math
import os
import re
import time
from pathlib import Path
from typing import Any

import platformdirs

from strands_code_cli.platform_io import (
    APP_CONFIG_DIR_NAME,
    REGION_RE,
    atomic_write_text,
    refuse_symlink,
)

CACHE_TTL_SECONDS = 24 * 3600
"""Disk-cache freshness for both live sources."""

FETCH_TIMEOUT_SECONDS = 15
"""Per-request network ceiling; turns never wait longer than this."""

_COOLDOWN_SECONDS = 10 * 60
"""In-process quiet period after a failed refresh (serve stale, don't spin)."""

_PRICING_ENDPOINT_REGION = "us-east-1"
"""Price List API exists only here, regardless of the queried region."""

_OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"
"""Public endpoint: per-model pricing + context_length, no key needed."""

_OPENROUTER_DECISION_MODELS_URL = (
    "https://openrouter.ai/api/v1/models?output_modalities=decisions"
)
"""Public endpoint: decision-capable models only, no key needed (D-06)."""

ROUTE_PREFIXES = ("global.", "us.", "eu.", "apac.", "au.", "jp.")
"""Cross-region routing prefixes (reused across cost and model; routed ids skip live)."""
_ROUTE_PREFIXES = ROUTE_PREFIXES

_REGION_PREFIX_RE = re.compile(r"^[A-Z]{2,4}[0-9]?-")
_USAGE_RE = re.compile(r"^(?P<core>.+)-(?P<direction>input|output)-tokens(?P<tier>.*)$")
_STANDARD_TIERS = ("", "-standard")


def _live_disabled() -> bool:
    """Kill switch for every non-static layer (tests + offline determinism)."""
    return os.environ.get("STRANDS_CODE_NO_LIVE_PRICING", "0") not in ("", "0")


def live_disabled() -> bool:
    """Public read of the static-only kill switch (resolution gating)."""
    return _live_disabled()


def _cache_dir() -> Path:
    """Writable cache home (overridable for tests)."""
    override = os.environ.get("STRANDS_CODE_CACHE_DIR")
    if override:
        return Path(override)
    return Path(platformdirs.user_cache_dir(APP_CONFIG_DIR_NAME))


_cooldown_until: dict[str, float] = {}


def _in_cooldown(key: str) -> bool:
    return _cooldown_until.get(key, 0.0) > time.time()


def _note_failure(key: str) -> None:
    _cooldown_until[key] = time.time() + _COOLDOWN_SECONDS


def _reset_cooldowns() -> None:
    """Test hook: clear the in-process failure backoff."""
    _cooldown_until.clear()


def _valid_region(region: str | None) -> str | None:
    """Return ``region`` iff it matches a canonical AWS region slug, else None."""
    if not isinstance(region, str):
        return None
    cleaned = region.strip()
    return cleaned if REGION_RE.fullmatch(cleaned) else None


def _read_cache(path: Path) -> dict[str, Any] | None:
    """Parsed cache payload, or None when missing/symlink/corrupt/wrong-shaped."""
    try:
        refuse_symlink(path, "pricing cache", max_ancestors=1)
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    return payload


def _write_cache(path: Path, payload: dict[str, Any]) -> None:
    """Best-effort atomic, symlink-refusing cache store (never raises)."""
    try:
        atomic_write_text(
            path,
            json.dumps(payload),
            mode=0o600,
            dir_mode=0o700,
            refuse_ancestors=1,
            label="pricing cache",
        )
    except (OSError, ValueError):
        pass


def _parse_fetched_at(payload: dict[str, Any]) -> float | None:
    """Return finite numeric ``fetched_at`` timestamp, or None when missing/corrupt."""
    raw = payload.get("fetched_at", 0)
    if isinstance(raw, bool):
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    return val if math.isfinite(val) else None


def _is_fresh_cache(payload: dict[str, Any] | None) -> bool:
    """Return True when ``payload`` exists and its ``fetched_at`` is within TTL."""
    if payload is None:
        return False
    ts = _parse_fetched_at(payload)
    return ts is not None and (time.time() - ts) < CACHE_TTL_SECONDS


def is_stale_payload(payload: dict[str, Any]) -> bool:
    """Return True when ``payload`` lacks a finite ``fetched_at`` or exceeded TTL."""
    ts = _parse_fetched_at(payload)
    return ts is None or (time.time() - ts) > CACHE_TTL_SECONDS


def valid_nonneg_price(raw: Any) -> float | None:
    """Parse ``raw`` as a non-negative finite USD price, else None."""
    if isinstance(raw, bool):
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    return val if math.isfinite(val) and val >= 0.0 else None


def _valid_pos_window(raw: Any) -> float | None:
    """Return positive finite float window when valid (rejecting bool), else None."""
    if (
        isinstance(raw, (int, float))
        and not isinstance(raw, bool)
        and math.isfinite(raw)
        and raw > 0
    ):
        return float(raw)
    return None


def _slot_pair(slot: Any) -> tuple[float, float] | None:
    """Return validated ``(in, out)`` non-negative prices from a slot dict."""
    if not isinstance(slot, dict) or "in" not in slot or "out" not in slot:
        return None
    p_in = valid_nonneg_price(slot["in"])
    p_out = valid_nonneg_price(slot["out"])
    if p_in is None or p_out is None:
        return None
    return (p_in, p_out)


def normalize(text: str) -> str:
    """Lowercase alnum-only fold for fuzzy record matching."""
    return re.sub(r"[^a-z0-9]", "", text.lower())


def parse_usagetype(usagetype: str) -> tuple[str, str] | None:
    """Split a Price List usagetype into (core, direction), or None.

    Standard on-demand records end in exactly ``-input-tokens`` /
    ``-output-tokens`` (optionally ``-standard``); batch, priority, flex,
    cache, and cross-region variants are rejected. The ``inferenceType``
    / ``feature`` attributes are NOT reliable discriminators (a priority
    record carries ``feature='On-demand Inference'`` while batch records
    share ``inferenceType='Input tokens'``), so the usagetype suffix is
    the arbiter. A trailing ``-mantle`` host marker is stripped.
    """
    core = _REGION_PREFIX_RE.sub("", usagetype, count=1)
    match = _USAGE_RE.match(core.lower())
    if match is None:
        return None
    if match.group("tier") not in _STANDARD_TIERS:
        return None
    body = match.group("core")
    if body.endswith("-mantle"):
        body = body[: -len("-mantle")]
    if not body:
        return None
    return (body, match.group("direction"))


def _strip_version(text: str) -> str:
    """Drop Bedrock date/version suffixes (``-20240307``, ``-v1:0``)."""
    text = re.sub(r"-\d{8}(?![0-9])", "", text)
    text = re.sub(r"[-_]v\d+:\d+$", "", text)
    return text


def model_candidates(model_id: str) -> list[str]:
    """Normalized match forms, most specific first.

    Routed ids (``us.``/``global.``/...) yield only the full form so they
    never match base on-demand records — they pay cross-region prices
    and fall through to LiteLLM/static instead.
    """
    tail = model_id.rsplit("/", 1)[-1]
    lowered = tail.lower()
    for prefix in _ROUTE_PREFIXES:
        if lowered.startswith(prefix):
            return [normalize(tail)]
    forms = [tail]
    if "." in tail:
        novendor = tail.split(".", 1)[1]
        forms.append(novendor)
        forms.append(_strip_version(novendor))
    return [normalize(form) for form in forms]


def _unit_to_per_1m(unit: str) -> float | None:
    """Scale a price-unit amount to per-1M-tokens, or None when unknown."""
    lowered = unit.lower()
    if "1k" in lowered:
        return 1000.0
    if "1m" in lowered:
        return 1.0
    if "token" in lowered:
        return 1_000_000.0
    return None


def _first_valid_dimension_price(terms: dict[str, Any]) -> float | None:
    """Return per-1M USD from the first valid OnDemand price dimension, else None."""
    for term in terms.values():
        dimensions = term.get("priceDimensions", {})
        if not isinstance(dimensions, dict):
            continue
        for dimension in dimensions.values():
            if not isinstance(dimension, dict):
                continue
            scale = _unit_to_per_1m(str(dimension.get("unit", "")))
            if scale is None:
                continue
            parsed = valid_nonneg_price(dimension.get("pricePerUnit", {}).get("USD"))
            if parsed is not None:
                scaled = parsed * scale
                if math.isfinite(scaled):
                    return scaled
    return None


def parse_price_record(item: dict[str, Any]) -> tuple[str, str, float] | None:
    """Reduce one Price List item to (core, direction, per-1M USD).

    The core keeps its raw (lowercased) shape for display; callers
    normalize for matching. Returns None for non-standard tiers,
    non-token units, and malformed items — the caller keeps scanning.
    """
    attributes = item.get("product", {}).get("attributes", {})
    if not isinstance(attributes, dict):
        return None
    usagetype = attributes.get("usagetype")
    if not isinstance(usagetype, str):
        return None
    parsed = parse_usagetype(usagetype)
    if parsed is None:
        return None
    terms = item.get("terms", {}).get("OnDemand", {})
    if not isinstance(terms, dict):
        return None
    usd = _first_valid_dimension_price(terms)
    return (parsed[0], parsed[1], usd) if usd is not None else None


def fetch_bedrock_records(region: str) -> list[dict[str, Any]] | None:
    """Raw standard-tier token records for a region, or None on failure.

    Two direction-filtered queries (server-side cut only; the usagetype
    suffix stays the tier arbiter). Lazy boto3 import, tight timeouts.
    """
    try:
        import boto3
        from botocore.config import Config
    except ImportError:
        return None
    try:
        client = boto3.client(
            "pricing",
            region_name=_PRICING_ENDPOINT_REGION,
            config=Config(
                connect_timeout=5,
                read_timeout=FETCH_TIMEOUT_SECONDS,
                retries={"max_attempts": 1},
            ),
        )
        items: list[dict[str, Any]] = []
        for direction in ("Input tokens", "Output tokens"):
            token: str | None = None
            while True:
                kwargs: dict[str, Any] = {
                    "ServiceCode": "AmazonBedrock",
                    "Filters": [
                        {
                            "Type": "TERM_MATCH",
                            "Field": "regionCode",
                            "Value": region,
                        },
                        {
                            "Type": "TERM_MATCH",
                            "Field": "inferenceType",
                            "Value": direction,
                        },
                    ],
                    "MaxResults": 100,
                }
                if token:
                    kwargs["NextToken"] = token
                page = client.get_products(**kwargs)
                for raw in page.get("PriceList", []):
                    try:
                        items.append(json.loads(raw))
                    except ValueError:
                        continue
                token = page.get("NextToken")
                if not token:
                    break
        return items
    except Exception:
        return None


def _store_bedrock(region: str, items: list[dict[str, Any]]) -> dict[str, Any]:
    """Parse records into the region cache payload and persist it."""
    prices: dict[str, dict[str, Any]] = {}
    publication: str | None = None
    for item in items:
        parsed = parse_price_record(item)
        if parsed is None:
            continue
        core, direction, per_1m = parsed
        slot = prices.setdefault(normalize(core), {"name": core})
        slot["in" if direction == "input" else "out"] = per_1m
        publication = publication or item.get("publicationDate")
    payload = {"fetched_at": time.time(), "publication": publication, "prices": prices}
    safe_region = _valid_region(region)
    if safe_region is not None:
        _write_cache(_cache_dir() / f"bedrock-pricing-{safe_region}.json", payload)
    return payload


def _bedrock_cache(region: str) -> dict[str, Any] | None:
    """Parsed core map for a region: fresh cache, refresh, or stale cache."""
    safe_region = _valid_region(region)
    if safe_region is None or _live_disabled():
        return None
    key = f"bedrock:{safe_region}"
    path = _cache_dir() / f"bedrock-pricing-{safe_region}.json"
    payload = _read_cache(path)
    if _is_fresh_cache(payload):
        return payload
    if _in_cooldown(key):
        return payload  # serve stale (or miss) without another attempt
    items = fetch_bedrock_records(safe_region)
    if items is None:
        _note_failure(key)
        return payload
    return _store_bedrock(safe_region, items)


def bedrock_live_price(
    model_id: str, region: str | None
) -> tuple[float, float, str] | None:
    """Standard on-demand (in, out) per-1M USD + provenance, else None."""
    safe_region = _valid_region(region)
    if safe_region is None or _live_disabled():
        return None
    cache = _bedrock_cache(safe_region)
    if not cache:
        return None
    prices = cache.get("prices", {})
    if not isinstance(prices, dict):
        return None
    for candidate in model_candidates(model_id):
        pair = _slot_pair(prices.get(candidate))
        if pair is not None:
            publication = cache.get("publication") or "undated"
            return (
                pair[0],
                pair[1],
                f"Bedrock live {safe_region} (pub {publication})",
            )
    return None


def resolve_region(explicit: str | None = None) -> str | None:
    """Bedrock region for live pricing: explicit, env override, or boto3 chain."""
    if explicit:
        return _valid_region(explicit)
    for variable in ("AWS_REGION", "AWS_DEFAULT_REGION"):
        raw = os.environ.get(variable)
        if raw:
            return _valid_region(raw)
    try:
        import boto3
    except ImportError:
        return None
    try:
        return _valid_region(boto3.Session().region_name)
    except Exception:
        return None


def _openrouter_id(model_id: str) -> str | None:
    """OpenRouter model id for aggregator-routed refs, else None."""
    lowered = model_id.lower()
    for prefix in ("litellm/openrouter/", "openrouter/"):
        if lowered.startswith(prefix):
            return model_id[len(prefix) :]
    return None


def is_openrouter_id(model_id: str) -> bool:
    """True when the ref routes through OpenRouter (either prefix form)."""
    return _openrouter_id(model_id) is not None


def fetch_openrouter_models() -> list[dict[str, Any]] | None:
    """Raw ``/models`` payload (public, no key), or None on failure."""
    import urllib.request

    try:
        request = urllib.request.Request(
            _OPENROUTER_MODELS_URL, headers={"User-Agent": "strands-code"}
        )
        with urllib.request.urlopen(request, timeout=FETCH_TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read().decode("utf-8"))
        models = payload.get("data", [])
        return models if isinstance(models, list) else None
    except Exception:
        return None


def fetch_openrouter_decision_models() -> list[dict[str, Any]] | None:
    """Raw decisions-filtered ``/models`` payload (public, no key), or None."""
    import urllib.request

    try:
        request = urllib.request.Request(
            _OPENROUTER_DECISION_MODELS_URL, headers={"User-Agent": "strands-code"}
        )
        with urllib.request.urlopen(request, timeout=FETCH_TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read().decode("utf-8"))
        models = payload.get("data", [])
        return models if isinstance(models, list) else None
    except Exception:
        return None


def _parse_openrouter_entry(model: Any) -> tuple[str, dict[str, float]] | None:
    """Parse one OpenRouter ``/models`` item into ``(id, {in?, out?, window?})``."""
    if not isinstance(model, dict):
        return None
    model_key = model.get("id")
    pricing = model.get("pricing", {})
    if not isinstance(model_key, str) or not isinstance(pricing, dict):
        return None
    entry: dict[str, float] = {}
    in_rate = valid_nonneg_price(pricing.get("prompt", 0.0))
    out_rate = valid_nonneg_price(pricing.get("completion", 0.0))
    if in_rate is not None and out_rate is not None:
        p_in = in_rate * 1_000_000
        p_out = out_rate * 1_000_000
        if math.isfinite(p_in) and math.isfinite(p_out):
            entry["in"] = p_in
            entry["out"] = p_out
    window = _valid_pos_window(model.get("context_length"))
    if window is not None:
        entry["window"] = window
    return (model_key, entry) if entry else None


def _models_entries(models: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """Parse a /models payload into the ``{id: {in?, out?, window?}}`` map."""
    entries: dict[str, dict[str, float]] = {}
    for model in models:
        parsed = _parse_openrouter_entry(model)
        if parsed is not None:
            entries[parsed[0]] = parsed[1]
    return entries


def _store_openrouter(models: list[dict[str, Any]]) -> dict[str, Any]:
    """Parse a /models payload into the cache payload and persist it."""
    payload = {"fetched_at": time.time(), "models": _models_entries(models)}
    _write_cache(_cache_dir() / "openrouter-models.json", payload)
    return payload


def _store_decisions(models: list[dict[str, Any]]) -> dict[str, Any]:
    """Parse a decisions-filtered payload into its cache payload (D-06)."""
    payload = {"fetched_at": time.time(), "models": _models_entries(models)}
    _write_cache(_cache_dir() / "openrouter-decision-models.json", payload)
    return payload


def _openrouter_cache() -> dict[str, Any] | None:
    """Parsed id map: fresh cache, refresh, or stale cache."""
    if _live_disabled():
        return None
    key = "openrouter"
    path = _cache_dir() / "openrouter-models.json"
    payload = _read_cache(path)
    if _is_fresh_cache(payload):
        return payload
    if _in_cooldown(key):
        return payload
    models = fetch_openrouter_models()
    if models is None:
        _note_failure(key)
        return payload
    return _store_openrouter(models)


def openrouter_entry(model_id: str) -> dict[str, float] | None:
    """Cached (in/out per-1M, window) for openrouter-routed ids, else None."""
    target = _openrouter_id(model_id)
    if target is None or _live_disabled():
        return None
    cache = _openrouter_cache()
    if not cache:
        return None
    models = cache.get("models", {})
    if not isinstance(models, dict):
        return None
    raw = models.get(target)
    if not isinstance(raw, dict):
        return None
    cleaned: dict[str, float] = {}
    pair = _slot_pair(raw)
    if pair is not None:
        cleaned["in"], cleaned["out"] = pair
    window = _valid_pos_window(raw.get("window"))
    if window is not None:
        cleaned["window"] = window
    return cleaned or None


ANTHROPIC_MODELS_CACHE_FILE = "anthropic-models.json"
"""Disk cache for live Anthropic /v1/models metadata (24h TTL)."""

_LITELLM_RATE_FIELDS: tuple[tuple[str, str], ...] = (
    ("in", "input_cost_per_token"),
    ("out", "output_cost_per_token"),
    ("cache_read", "cache_read_input_token_cost"),
    ("cache_write", "cache_creation_input_token_cost"),
)


def _litellm_keys(model_id: str) -> list[str]:
    """Ordered LiteLLM lookup keys from exact id to bare tail."""
    lowered = model_id.lower()
    tail = model_id.rsplit("/", 1)[-1]
    if lowered.startswith("google/"):
        keys = [f"gemini/{tail}", tail, model_id]
    elif lowered.startswith(("anthropic/", "openai/")):
        prefix = lowered.partition("/")[0]
        keys = [model_id, tail, f"{prefix}/{tail}"]
    elif lowered.startswith("meta/"):
        keys = [model_id, f"meta/{tail}", tail]
    else:
        keys = [model_id, tail, f"bedrock/{tail}", f"bedrock_mantle/{tail}"]
        if not lowered.startswith("bedrock/"):
            keys.append(f"bedrock/{model_id}")
    target = _openrouter_id(model_id)
    if target is not None:
        keys.extend([target, f"openrouter/{target}", f"litellm/openrouter/{target}"])
    if not lowered.startswith("google/") and "gemini" in tail.lower():
        keys.extend([f"gemini/{tail}", tail])
    if not lowered.startswith("meta/") and tail.lower().startswith("muse-"):
        keys.extend([f"meta/{tail}", tail])
    return list(dict.fromkeys(keys))


def _parse_litellm_entry(raw: Any) -> dict[str, float] | None:
    """Parse one bundled LiteLLM record into per-1M rates (with cache) and window."""
    if not isinstance(raw, dict):
        return None
    entry: dict[str, float] = {}
    for dst_key, src_key in _LITELLM_RATE_FIELDS:
        val = raw.get(src_key)
        if val is None:
            continue
        if isinstance(val, bool):
            return None
        try:
            per_1m = float(val) * 1_000_000
        except (TypeError, ValueError):
            return None
        if math.isfinite(per_1m) and per_1m >= 0.0:
            entry[dst_key] = per_1m
    window = _valid_pos_window(raw.get("max_input_tokens"))
    if window is not None:
        entry["window"] = window
    return entry or None


def litellm_entry(model_id: str) -> dict[str, float] | None:
    """Bundled-model-cost (in/cache/out per-1M, window) when installed, else None.

    Partial entries are fine — a price without a window (or vice versa)
    still merges with the other layers field by field.
    """
    try:
        import litellm
    except ImportError:
        return None
    table = getattr(litellm, "model_cost", None)
    if not isinstance(table, dict):
        return None
    for key in _litellm_keys(model_id):
        parsed = _parse_litellm_entry(table.get(key))
        if parsed is not None:
            return parsed
    return None


def store_anthropic_models(entries: list[dict[str, Any]]) -> None:
    """Persist Anthropic ``/v1/models`` metadata entries for 24h (no secrets)."""
    if _live_disabled() or not entries:
        return
    models: dict[str, dict[str, Any]] = {}
    for raw in entries:
        if not isinstance(raw, dict):
            continue
        raw_id = raw.get("id")
        if not isinstance(raw_id, str) or not raw_id.strip():
            continue
        tail = raw_id.strip().removeprefix("anthropic/")
        cleaned = {k: v for k, v in raw.items() if v is not None}
        cleaned["id"] = tail
        models[tail] = cleaned
    if not models:
        return
    _write_cache(
        _cache_dir() / ANTHROPIC_MODELS_CACHE_FILE,
        {"fetched_at": time.time(), "models": models},
    )


def anthropic_models_cache() -> dict[str, dict[str, Any]]:
    """Fresh 24h cached Anthropic ``/v1/models`` metadata keyed by model id."""
    if _live_disabled():
        return {}
    payload = _read_cache(_cache_dir() / ANTHROPIC_MODELS_CACHE_FILE)
    if not _is_fresh_cache(payload):
        return {}
    assert payload is not None
    models = payload.get("models")
    return dict(models) if isinstance(models, dict) else {}


def anthropic_model_entry(model_id: str) -> dict[str, Any] | None:
    """Cached metadata for an ``anthropic/`` or bare Claude model id, or None."""
    if _live_disabled() or not model_id:
        return None
    lowered = model_id.lower()
    if lowered.startswith("anthropic/"):
        tail = model_id.split("/", 1)[1]
    elif "/" not in model_id:
        tail = model_id
    else:
        return None
    entry = anthropic_models_cache().get(tail)
    return dict(entry) if isinstance(entry, dict) else None


def refresh_caches(region: str | None = None) -> dict[str, Any]:
    """Force-refetch every live source, bypassing TTL and cooldown.

    Explicit user action (``/cost refresh``): failures are reported in
    the summary, never raised, and previously cached data is kept.
    """
    summary: dict[str, Any] = {}
    if _live_disabled():
        return {"disabled": True}
    resolved = _valid_region(region) if region is not None else resolve_region()
    if resolved is None:
        summary["bedrock"] = {"region": region, "error": "no valid region resolved"}
    else:
        items = fetch_bedrock_records(resolved)
        if items is None:
            summary["bedrock"] = {
                "region": resolved,
                "error": "fetch failed (no creds, denied, or unreachable)",
            }
        else:
            payload = _store_bedrock(resolved, items)
            _cooldown_until.pop(f"bedrock:{resolved}", None)
            summary["bedrock"] = {
                "region": resolved,
                "models": len(payload.get("prices", {})),
                "publication": payload.get("publication"),
            }
    models = fetch_openrouter_models()
    if models is None:
        summary["openrouter"] = {"error": "fetch failed (unreachable)"}
    else:
        payload = _store_openrouter(models)
        _cooldown_until.pop("openrouter", None)
        summary["openrouter"] = {"models": len(payload.get("models", {}))}
    decisions = fetch_openrouter_decision_models()
    if decisions is None:
        summary["decisions"] = {"error": "fetch failed (unreachable)"}
    else:
        payload = _store_decisions(decisions)
        summary["decisions"] = {"models": len(payload.get("models", {}))}
    return summary


def cached_tables(region: str | None = None) -> dict[str, Any]:
    """Cached payloads for inspection (no network, failures read as None)."""
    resolved = _valid_region(region) if region is not None else resolve_region()
    bedrock = None
    if resolved is not None:
        payload = _read_cache(_cache_dir() / f"bedrock-pricing-{resolved}.json")
        if isinstance(payload, dict):
            bedrock = payload
    openrouter = _read_cache(_cache_dir() / "openrouter-models.json")
    if not isinstance(openrouter, dict):
        openrouter = None
    decisions = _read_cache(_cache_dir() / "openrouter-decision-models.json")
    if not isinstance(decisions, dict):
        decisions = None
    return {
        "region": resolved,
        "bedrock": bedrock,
        "openrouter": openrouter,
        "decisions": decisions,
    }
