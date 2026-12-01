"""Cross-model history conversion, canonical hashing & resume normalization."""

from __future__ import annotations

import base64
import copy
import hashlib
import json
import re
import warnings
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from strands_code_cli.model.model_switch import (
    SUMMARY_LABEL,
    TRACE_LABEL,
    _provider_of,
    _vendor_of,
    normalize_model_ref,
    same_provider,
    same_vendor,
    supports_documents,
    supports_images,
    supports_reasoning,
)

_MEDIA_PLACEHOLDER_RE = re.compile(r"\[(?:image|video|document): [^,\]]*, \d+ bytes\]")
"""Matches the media placeholders convert_history emits (kept in sync)."""

_MEDIA_BLOCK_KEYS = frozenset({"image", "video", "document"})

_IGNORED_CANONICAL_KEYS = (
    frozenset({"reasoningContent", "injected", "summary"}) | _MEDIA_BLOCK_KEYS
)


def to_stash_json(obj: Any) -> str:
    """Serialize stash payloads; image/video bytes survive as base64."""

    def _default(value: Any) -> Any:
        if isinstance(value, bytes):
            return {"__bytes_b64__": base64.b64encode(value).decode("ascii")}
        raise TypeError(
            f"Object of type {type(value).__name__} is not JSON serializable"
        )

    return json.dumps(obj, sort_keys=True, default=_default)


def from_stash_json(raw: str) -> Any:
    """Inverse of :func:`to_stash_json`; raises ValueError on bad input."""

    def _hook(value: Any) -> Any:
        if isinstance(value, dict) and set(value) == {"__bytes_b64__"}:
            return base64.b64decode(value["__bytes_b64__"])
        return value

    try:
        return json.loads(raw, object_hook=_hook)
    except (ValueError, base64.binascii.Error) as exc:
        raise ValueError(f"Invalid stash JSON: {exc}") from exc


def _is_ignored_canonical_text(block: dict[str, Any]) -> bool:
    """True when ``block`` is a synthetic trace, summary, or media placeholder text."""
    text = block.get("text")
    return isinstance(text, str) and (
        text.startswith((TRACE_LABEL, SUMMARY_LABEL))
        or _MEDIA_PLACEHOLDER_RE.fullmatch(text) is not None
    )


def _canonical_tool_result(tool_result: dict[str, Any]) -> dict[str, Any]:
    """Strip media and synthetic placeholder blocks inside toolResult['content']."""
    content = tool_result.get("content")
    if not isinstance(content, list):
        return tool_result
    filtered = [
        item
        for item in content
        if not (
            isinstance(item, dict)
            and (
                bool(item.keys() & _MEDIA_BLOCK_KEYS)
                or _is_ignored_canonical_text(item)
            )
        )
    ]
    return {**tool_result, "content": filtered}


def _canonical_block(block: Any) -> dict[str, Any] | None:
    """Normalize one ContentBlock for prefix hashing, or None to drop."""
    if not isinstance(block, dict):
        return None
    if block.keys() & _IGNORED_CANONICAL_KEYS or _is_ignored_canonical_text(block):
        return None
    tool_use = block.get("toolUse")
    if isinstance(tool_use, dict) and "reasoningSignature" in tool_use:
        cleaned = {k: v for k, v in tool_use.items() if k != "reasoningSignature"}
        return {**block, "toolUse": cleaned}
    tool_result = block.get("toolResult")
    if isinstance(tool_result, dict):
        return {**block, "toolResult": _canonical_tool_result(tool_result)}
    return block


def canonical_prefix_hash(messages: list[dict[str, Any]]) -> str:
    """Stable fingerprint of a history prefix across thinking conversions.

    Canonical form drops reasoningContent blocks, InjectedBlocks, labeled
    trace texts, media blocks/placeholders, and toolUse thought signatures
    (every direction of the block conversions), so a stash taken before a
    switch still matches after text-ification round-trips or memory reloads
    — while a compaction summary, /clear, or any real edit breaks the
    match. The restore path uses this instead of trusting message count
    alone.
    """
    canonical = []
    for message in messages:
        blocks = []
        for block in message.get("content", []):
            normalized = _canonical_block(block)
            if normalized is not None:
                blocks.append(normalized)
        canonical.append({"role": message.get("role"), "content": blocks})
    return hashlib.sha256(to_stash_json(canonical).encode("utf-8")).hexdigest()


def _convert_tool_use_block(
    block: dict[str, Any], reasoning_ok: bool
) -> dict[str, Any]:
    """Deep-copy one toolUse block, stripping foreign thought signatures."""
    copied = copy.deepcopy(block)
    if not reasoning_ok and isinstance(copied.get("toolUse"), dict):
        copied["toolUse"].pop("reasoningSignature", None)
    return copied


def _warn_dropped_reasoning(
    new_id: str, text: str, reasoning_ok: bool, signed: bool
) -> None:
    """Warn when stripping reasoningContent unless target cleanly accepts unsigned traces."""
    target_provider = _provider_of(normalize_model_ref(new_id))
    if reasoning_ok and not signed and target_provider in ("openai", "meta"):
        return
    outcome = "trace kept as text." if text.strip() else "trace dropped."
    warnings.warn(
        f"Dropping reasoningContent for {new_id!r}; {outcome}",
        stacklevel=4,
    )


def _has_redacted_content(payload: dict[str, Any]) -> bool:
    """True when ``redactedContent`` carries non-empty bytes or non-blank text."""
    redacted = payload.get("redactedContent")
    if isinstance(redacted, (bytes, bytearray)):
        return len(redacted) > 0
    return isinstance(redacted, str) and bool(redacted.strip())


def _expected_reasoning_provider(new_id: str) -> str | None:
    """Return Strands ``providerData.provider`` tag accepted by ``new_id``."""
    norm = normalize_model_ref(new_id)
    provider = _provider_of(norm)
    if provider in ("openai", "bedrock-mantle", "meta"):
        return "openai_responses"
    vendor = _vendor_of(norm)
    if vendor in ("anthropic", "google"):
        return vendor
    return None


def _provider_data_matches_target(payload: dict[str, Any], new_id: str) -> bool:
    """True when ``providerData`` is absent (legacy) or names ``new_id``'s provider."""
    provider_data = payload.get("providerData")
    if provider_data is None:
        return True
    if not isinstance(provider_data, dict):
        return False
    tag = provider_data.get("provider")
    return (
        isinstance(tag, str)
        and bool(tag.strip())
        and tag.strip() == _expected_reasoning_provider(new_id)
    )


def _has_replayable_provider_data(payload: dict[str, Any], new_id: str) -> bool:
    """True for stateless ``openai_responses`` ``providerData`` with non-empty ``data``."""
    provider_data = payload.get("providerData")
    return (
        isinstance(provider_data, dict)
        and provider_data.get("provider") == "openai_responses"
        and _expected_reasoning_provider(new_id) == "openai_responses"
        and isinstance(provider_data.get("data"), dict)
        and bool(provider_data["data"])
    )


def _can_preserve_reasoning_block(
    payload: dict[str, Any], new_id: str, reasoning_ok: bool, signed: bool
) -> bool:
    """True when ``reasoningContent`` matches ``new_id`` and holds replay proof."""
    if not reasoning_ok or not _provider_data_matches_target(payload, new_id):
        return False
    return (
        signed
        or _has_redacted_content(payload)
        or _has_replayable_provider_data(payload, new_id)
    )


def _convert_reasoning_block(
    block: dict[str, Any], new_id: str, reasoning_ok: bool
) -> dict[str, Any] | None:
    """Convert one reasoningContent block: round-trip, trace text, or drop.

    Only target-matched signed, redacted, or replayable ``providerData``
    thinking round-trips; unsigned, foreign, or malformed thinking becomes
    labeled trace text (warn), and empty traces drop.
    """
    # LiteLLM precedent (BerriAI/litellm#9063, same crash class):
    # only target-matched signed/redacted/replayable thinking round-trips;
    # unsigned or foreign thinking becomes text, empty traces drop.
    raw_payload = block.get("reasoningContent")
    payload = raw_payload if isinstance(raw_payload, dict) else {}
    raw_rt = payload.get("reasoningText")
    reasoning_text = raw_rt if isinstance(raw_rt, dict) else {}
    raw_text = reasoning_text.get("text")
    text = raw_text if isinstance(raw_text, str) else ""
    sig = reasoning_text.get("signature")
    signed = isinstance(sig, str) and bool(sig.strip())
    if _can_preserve_reasoning_block(payload, new_id, reasoning_ok, signed):
        return copy.deepcopy(block)
    _warn_dropped_reasoning(new_id, text, reasoning_ok, signed)
    if text.strip():
        return {"text": f"{TRACE_LABEL}\n{text}"}
    return None


def _safe_placeholder_token(raw: Any, default: str) -> str:
    text = str(raw if raw is not None else default)
    return text.replace(",", " ").replace("]", "").strip() or default


def _media_placeholder_block(block: dict[str, Any]) -> dict[str, Any]:
    """Placeholder text for an image/video/document block on a media-less target."""
    kind = (
        "document"
        if "document" in block
        else ("image" if "image" in block else "video")
    )
    raw_payload = block.get(kind)
    payload = raw_payload if isinstance(raw_payload, dict) else {}
    raw_source = payload.get("source")
    source = raw_source if isinstance(raw_source, dict) else {}
    data = source.get("bytes")
    size = len(data) if isinstance(data, (bytes, bytearray)) else 0
    fmt = _safe_placeholder_token(payload.get("format"), "unknown")
    if kind == "document":
        name = _safe_placeholder_token(payload.get("name"), "document")
        return {"text": f"[document: {name}/{fmt}, {size} bytes]"}
    return {"text": f"[{kind}: {fmt}, {size} bytes]"}


def _convert_summary_block(block: dict[str, Any], new_id: str) -> dict[str, Any] | None:
    """Keep Anthropic SummaryBlock verbatim only on Anthropic targets."""
    payload = block.get("summary")
    if not isinstance(payload, dict):
        return None
    target_provider = _provider_of(normalize_model_ref(new_id))
    source_provider = payload.get("provider")
    if target_provider == "anthropic" and source_provider in (None, "anthropic"):
        return copy.deepcopy(block)
    text = payload.get("text")
    if isinstance(text, str) and text.strip():
        return {"text": f"{SUMMARY_LABEL}\n{text}"}
    return None


def _block_modality_allowed(
    item: Mapping[str, Any], images_ok: bool, documents_ok: bool
) -> bool:
    """Return True when the block's media modality is supported by the target."""
    if not images_ok and ("image" in item or "video" in item):
        return False
    if not documents_ok and "document" in item:
        return False
    return True


def _convert_tool_result_item(item: Any, *, images_ok: bool, documents_ok: bool) -> Any:
    """Replace unsupported nested media blocks inside toolResult['content']."""
    if isinstance(item, Mapping) and not _block_modality_allowed(
        item, images_ok, documents_ok
    ):
        return _media_placeholder_block(dict(item))
    return item


def _convert_tool_result_block(
    block: Mapping[str, Any], *, images_ok: bool, documents_ok: bool
) -> dict[str, Any]:
    """Deep-copy one toolResult block, converting unsupported nested media."""
    copied = copy.deepcopy(dict(block))
    if images_ok and documents_ok:
        return copied
    tool_result = copied.get("toolResult")
    if isinstance(tool_result, dict) and isinstance(tool_result.get("content"), list):
        tool_result["content"] = [
            _convert_tool_result_item(
                item, images_ok=images_ok, documents_ok=documents_ok
            )
            for item in tool_result["content"]
        ]
    return copied


def convert_media_block(
    block: Mapping[str, Any],
    *,
    media_ok: bool = True,
    images_ok: bool | None = None,
    documents_ok: bool | None = None,
) -> dict[str, Any]:
    """Deep-copy a ContentBlock, converting unsupported top-level or nested media."""
    img_ok = media_ok if images_ok is None else images_ok
    doc_ok = media_ok if documents_ok is None else documents_ok
    if not _block_modality_allowed(block, img_ok, doc_ok):
        return _media_placeholder_block(dict(block))
    if "toolResult" in block:
        return _convert_tool_result_block(block, images_ok=img_ok, documents_ok=doc_ok)
    return copy.deepcopy(dict(block))


def _convert_block(
    block: dict[str, Any],
    new_id: str,
    reasoning_ok: bool,
    images_ok: bool,
    documents_ok: bool,
) -> dict[str, Any] | None:
    """Convert one ContentBlock across providers, returning None to drop."""
    if "reasoningContent" in block:
        return _convert_reasoning_block(block, new_id, reasoning_ok)
    if "summary" in block:
        return _convert_summary_block(block, new_id)
    if "toolUse" in block:
        return _convert_tool_use_block(block, reasoning_ok)
    return convert_media_block(block, images_ok=images_ok, documents_ok=documents_ok)


def _append_or_merge_converted(
    converted: list[dict[str, Any]],
    new_message: dict[str, Any],
    *,
    dropped_since_last: bool,
) -> bool:
    """Append a non-empty converted message, merging across a dropped-message gap."""
    if not new_message["content"]:
        return True
    if (
        dropped_since_last
        and converted
        and converted[-1].get("role") == new_message.get("role")
    ):
        converted[-1]["content"].extend(new_message["content"])
        return False
    converted.append(new_message)
    return False


def convert_history(
    messages: list[dict[str, Any]], old_id: str, new_id: str
) -> list[dict[str, Any]]:
    """Convert SDK ContentBlocks from the old model id to the new one.

    - reasoningContent round-trips only for harness-verified thinking
      targets sharing BOTH source vendor and provider AND carrying a
      non-empty signature (or redactedContent); everything else becomes
      labeled trace text (``TRACE_LABEL`` + original; warn), with empty
      traces dropped.
    - Anthropic ``SummaryBlock`` keeps verbatim on Anthropic targets and
      becomes ``SUMMARY_LABEL`` text elsewhere.
    - toolUse drops foreign ``reasoningSignature`` on non-reasoning targets;
      top-level and nested ``toolResult`` media blocks -> placeholder text
      on media-less targets.
    - Empty converted messages are omitted and adjacent same-role turns
      merge to preserve strict role alternation.
    """
    reasoning_ok = (
        supports_reasoning(new_id)
        and same_vendor(old_id, new_id)
        and same_provider(old_id, new_id)
    )
    images_ok = supports_images(new_id)
    documents_ok = supports_documents(new_id)
    converted: list[dict[str, Any]] = []
    dropped_since_last = False
    for message in messages:
        new_message = {"role": message.get("role"), "content": []}
        for key, value in message.items():
            if key not in ("role", "content"):
                new_message[key] = copy.deepcopy(value)
        for block in message.get("content", []):
            converted_block = _convert_block(
                block, new_id, reasoning_ok, images_ok, documents_ok
            )
            if converted_block is not None:
                new_message["content"].append(converted_block)
        dropped_since_last = _append_or_merge_converted(
            converted, new_message, dropped_since_last=dropped_since_last
        )
    return converted


def _has_reasoning(messages: list[dict[str, Any]]) -> bool:
    """True when any block carries reasoningContent, SummaryBlock, or signature."""
    return any(
        "reasoningContent" in block
        or "summary" in block
        or (
            isinstance(block.get("toolUse"), dict)
            and "reasoningSignature" in block["toolUse"]
        )
        for msg in messages
        for block in msg.get("content", [])
    )


def _resolve_resume_source(
    messages: list[dict[str, Any]], rich: Any, prior_model: str | None
) -> tuple[str, bool]:
    """Return ``(source_model_id, stale_rich)`` for resumed history checks."""
    if (
        isinstance(prior_model, str)
        and prior_model.strip()
        and prior_model != "__resumed__"
    ):
        return (normalize_model_ref(prior_model.strip()), False)
    rich_id = getattr(rich, "model_id", None)
    if isinstance(rich_id, str) and rich_id.strip() and rich_id != "__resumed__":
        if getattr(rich, "messages", None) is not None:
            if getattr(rich, "length", None) == len(messages) and getattr(
                rich, "prefix_hash", None
            ) == canonical_prefix_hash(messages):
                return (normalize_model_ref(rich_id.strip()), False)
            return ("__resumed__", True)
        return (normalize_model_ref(rich_id.strip()), False)
    return ("__resumed__", False)


def _needs_bedrock_resume_conversion(
    messages: list[dict[str, Any]], source_id: str, stale_rich: bool
) -> bool:
    """True when Bedrock resume must convert SummaryBlocks or foreign thinking."""
    if stale_rich:
        return True
    has_non_bedrock_source = (
        source_id != "__resumed__" and _provider_of(source_id) != "bedrock"
    )
    for msg in messages:
        for block in msg.get("content", []):
            if "summary" in block:
                return True
            if (
                isinstance(block.get("toolUse"), dict)
                and "reasoningSignature" in block["toolUse"]
            ):
                return True
            if has_non_bedrock_source and "reasoningContent" in block:
                return True
    return False


def _stash_resumed_history(
    rich: Any, source: list[dict[str, Any]], old_id: str, stash_path: Path | None
) -> None:
    """Capture original reasoning-rich resumed history before in-place conversion."""
    if (
        rich is None
        or getattr(rich, "messages", None) is not None
        or not _has_reasoning(source)
    ):
        return
    rich.messages = copy.deepcopy(source)
    rich.model_id = (
        old_id if old_id != "__resumed__" else (rich.model_id or "__resumed__")
    )
    rich.length = len(source)
    rich.prefix_hash = canonical_prefix_hash(source)
    if stash_path is not None:
        rich.save(stash_path)


def prepare_resumed_history(
    agent: Any,
    current_model: str,
    rich: Any = None,
    stash_path: Path | None = None,
    *,
    prior_model: str | None = None,
) -> bool:
    """Normalize persisted session history on launch for the opening model (D-04).

    Media-capable Bedrock targets leave ``agent.messages`` untouched when
    history originates on Bedrock so upstream ``#5166`` / ``drop_block``
    strip ``reasoningContent`` dynamically on the wire without losing
    snapshot traces. Non-Bedrock targets, media-less Bedrock targets,
    and histories carrying Anthropic ``SummaryBlock``s, Gemini signatures,
    or known non-Bedrock thinking convert in place and preserve raw
    traces into ``rich``. Same-provider Anthropic/Gemini resumes with
    known matching ``prior_model`` keep signed thinking intact.

    Returns:
        ``True`` if ``agent.messages`` was converted in place, else ``False``.
    """
    messages = getattr(agent, "messages", None)
    if not messages:
        return False
    target = normalize_model_ref(current_model)
    old_id, stale_rich = _resolve_resume_source(messages, rich, prior_model)
    if (
        _provider_of(target) == "bedrock"
        and supports_images(target)
        and supports_documents(target)
        and not _needs_bedrock_resume_conversion(messages, old_id, stale_rich)
    ):
        return False
    source = list(messages)
    converted = convert_history(source, old_id, target)
    if converted == source:
        return False
    _stash_resumed_history(rich, source, old_id, stash_path)
    del agent.messages[:]
    agent.messages.extend(converted)
    return True
