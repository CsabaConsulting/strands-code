"""Loop-owned rich thinking history stash and live /model switch execution."""

from __future__ import annotations

import copy
import logging
from pathlib import Path
from typing import Any

import strands_code_cli.routing.strategy as routing_strategy_mod
from strands_code_cli.cost.cost_context import compact_messages, model_summarize
from strands_code_cli.loop.metrics import explicit_save
from strands_code_cli.model.history import (
    _has_reasoning,
    canonical_prefix_hash,
    convert_history,
    from_stash_json,
    to_stash_json,
)
from strands_code_cli.model.model_switch import (
    MODEL_REFUSAL,
    UNARY_TOOL_MODE_NOTE,
    estimate_fit,
    normalize_model_ref,
    same_provider,
    same_vendor,
    supports_reasoning,
    supports_streaming_tools,
)
from strands_code_cli.model.provider_id import provider_of
from strands_code_cli.model.resolve import apply_switch
from strands_code_cli.platform_io import atomic_write_text, refuse_symlink
from strands_code_cli.session.session_index import SessionIndex
from strands_code_cli.ui.console import console
from strands_code_cli.ui.output import print_plain

logger = logging.getLogger(__name__)

_RICH_STASH_VERSION = 1


def _is_valid_stash_payload(data: Any) -> bool:
    """Validate deserialized rich-history stash structure before applying."""
    if not isinstance(data, dict) or data.get("version") != _RICH_STASH_VERSION:
        return False
    if not (
        isinstance(data.get("model_id"), str)
        and isinstance(data.get("length"), int)
        and isinstance(data.get("prefix_hash"), str)
    ):
        return False
    msgs = data.get("messages")
    return isinstance(msgs, list) and all(isinstance(m, dict) for m in msgs)


class RichHistory:
    """Richest-variant stash for switch-back (MODEL-01 preservation).

    Single slot, loop-owned: each switch stashes the pre-conversion source
    when it carries thinking blocks; switching to a same-vendor
    reasoning-capable target restores the stash plus the turns made while
    away. Bounded (one deepcopy, replaced per switch) and fail-safe
    (restores only when the canonical prefix hash proves no compaction,
    clear, or edit trimmed underneath the stash point).

    The stash persists to a sidecar file per session, so a switch-back
    after resume restores native thinking instead of re-stripping it.
    """

    def __init__(self) -> None:
        self.messages: list | None = None
        self.model_id: str | None = None
        self.length: int = 0
        self.prefix_hash: str | None = None

    def reset(self) -> None:
        """Drop the stash (history was cleared or compacted underneath)."""
        self.messages = None
        self.model_id = None
        self.length = 0
        self.prefix_hash = None

    def save(self, path: Path | None) -> None:
        """Persist the stash; an empty stash removes any stale file.

        Fail-soft: filesystem errors are logged, never raised.
        """
        if path is None:
            return
        if self.messages is None or self.model_id is None:
            try:
                refuse_symlink(path, "rich stash", max_ancestors=2)
                path.unlink(missing_ok=True)
            except (OSError, ValueError) as exc:
                logger.warning("Rich stash cleanup failed: %s", exc)
            return
        try:
            atomic_write_text(
                path,
                to_stash_json(
                    {
                        "version": _RICH_STASH_VERSION,
                        "model_id": self.model_id,
                        "length": self.length,
                        "prefix_hash": self.prefix_hash,
                        "messages": self.messages,
                    }
                ),
                mode=0o600,
                dir_mode=0o700,
                refuse_ancestors=2,
                label="rich stash",
            )
        except (OSError, TypeError, ValueError) as exc:
            logger.warning("Rich stash save failed: %s", exc)

    @classmethod
    def load(cls, path: Path | None) -> RichHistory:
        """Load a persisted stash; missing, symlinked, or corrupt files load empty."""
        rich = cls()
        if path is None:
            return rich
        try:
            refuse_symlink(path, "rich stash", max_ancestors=2)
            data = from_stash_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return rich
        if not _is_valid_stash_payload(data):
            return rich
        rich.messages = data["messages"]
        rich.model_id = data["model_id"]
        rich.length = data["length"]
        rich.prefix_hash = data["prefix_hash"]
        return rich


def _has_thinking(messages: list) -> bool:
    """True when any content block carries reasoningContent or toolUse thought sig."""
    return _has_reasoning(messages)


def _turn_appended_empty(before: int, messages: list) -> bool:
    """True when the turn recorded its user message but zero content blocks.

    The observed shape is ``[user, assistant(content=[])]`` — a successful
    turn whose output never landed (376 billed output tokens, nothing
    kept). Anything else (nothing appended, no user message, any content
    block at all) is not an empty turn: retrying blind there risks
    duplicating side effects or scrambling role order.
    """
    appended = list(messages)[before:]
    if not appended or not any(m.get("role") == "user" for m in appended):
        return False
    return not any(m.get("content") for m in appended if m.get("role") == "assistant")


def _should_restore_rich(rich: RichHistory | None, new_id: str, source: list) -> bool:
    """True when stashed provider-native thinking/summary blocks can restore."""
    if (
        rich is None
        or rich.messages is None
        or rich.model_id is None
        or rich.prefix_hash is None
    ):
        return False
    can_restore_provider = supports_reasoning(new_id) or (
        provider_of(new_id) == "anthropic"
    )
    if not (
        can_restore_provider
        and same_vendor(rich.model_id, new_id)
        and same_provider(rich.model_id, new_id)
    ):
        return False
    return (
        len(source) >= rich.length
        and canonical_prefix_hash(source[: rich.length]) == rich.prefix_hash
    )


def _convert_restore_or_source(
    source: list[dict[str, Any]],
    current_model: str,
    new_id: str,
    rich: RichHistory | None,
) -> tuple[list[dict[str, Any]], bool]:
    """Convert rich prefix (under rich.model_id) and away-model tail separately."""
    if _should_restore_rich(rich, new_id, source):
        assert (
            rich is not None and rich.messages is not None and rich.model_id is not None
        )
        prefix = convert_history(copy.deepcopy(rich.messages), rich.model_id, new_id)
        tail = convert_history(
            copy.deepcopy(source[rich.length :]), current_model, new_id
        )
        return (prefix + tail, True)
    return (convert_history(source, current_model, new_id), False)


def _apply_converted_messages(
    agent: Any,
    converted: list[dict[str, Any]],
    new_id: str,
    model_obj: Any,
) -> str:
    """Swap converted messages onto ``agent`` and compact when over context fit."""
    fits, _pct, _tokens = estimate_fit(converted, new_id, model=model_obj)
    del agent.messages[:]
    agent.messages.extend(converted)
    if fits:
        return "kept"
    kept = compact_messages(agent, summarize=lambda old: model_summarize(agent, old))
    return "compacted" if kept < len(converted) else "kept"


def _maybe_update_rich_stash(
    rich: RichHistory | None,
    restored: bool,
    converted: list[dict[str, Any]],
    source: list[dict[str, Any]],
    new_id: str,
    current_model: str,
) -> None:
    """Stash the richest thinking history after a model switch when applicable."""
    if rich is None:
        return
    stash_src = converted if restored else source
    stash_model = new_id if restored else current_model
    if _has_thinking(stash_src):
        rich.messages = copy.deepcopy(stash_src)
        rich.model_id = stash_model
        rich.length = len(stash_src)
        rich.prefix_hash = canonical_prefix_hash(stash_src)


def apply_model_action(
    agent: Any,
    new_id: str,
    *,
    turn_running: bool,
    current_model: str,
    rich: RichHistory | None = None,
    effort: str | None = None,
) -> tuple[str | None, str]:
    """Apply a validated /model selection (loop-owned; never the router).

    Idle only: a running turn gets the immediate refusal reply, never a
    queue (D-01 fail-closed). Otherwise restore-then-convert (the rich
    stash when switching back to a same-vendor, same-provider model),
    convert-when-fits else summarize-old + keep-recent +
    replay-last-user-message, then the tracer-winning in-place swap.

    Args:
        agent: Live session agent.
        new_id: Validated ``provider/name`` selection (verbatim; profile
            ARNs are normalized to tails, and the switch resolves before
            any history mutation so failures leave the session untouched).
        turn_running: True when a turn is in flight → refuse.
        current_model: Active model id string for the fit estimate.
        rich: Loop-owned richest-variant stash (None → convert only).
        effort: Routed thinking level (None → harness default, the
            manual-/model-switch behavior).

    Returns:
        ``(resolved_id, reply)``; resolved_id is None on refusal.
    """
    if turn_running:
        return (None, MODEL_REFUSAL)
    new_id = normalize_model_ref(new_id)
    # Switch first: resolve raises before any history mutation, so a bad
    # selection leaves the session (model AND messages) untouched.
    _model, resolved_id = apply_switch(agent, new_id, effort=effort)
    source = list(agent.messages)
    converted, restored = _convert_restore_or_source(
        source, current_model, new_id, rich
    )
    mode_word = _apply_converted_messages(agent, converted, new_id, _model)
    _maybe_update_rich_stash(rich, restored, converted, source, new_id, current_model)
    count = len(agent.messages)
    suffix = ", thinking restored" if restored else ""
    tools_note = (
        f" {UNARY_TOOL_MODE_NOTE.format(model_id=new_id)}"
        if provider_of(new_id) == "bedrock" and not supports_streaming_tools(new_id)
        else ""
    )
    return (
        resolved_id,
        f"Model: {new_id} — conversation continued ({count} messages {mode_word}{suffix}).{tools_note}",
    )


def _clear_agent_base_url_on_provider_change(agent: Any, new_model: str) -> None:
    """Drop in-memory custom base_url/api_mode when switching to another provider."""
    owner = getattr(agent, "_base_url_provider", None)
    if (
        not owner
        or provider_of(normalize_model_ref(new_model), unwrap_litellm=True) == owner
    ):
        return
    agent._base_url = None
    agent._base_url_provider = None
    if hasattr(agent, "_api_mode"):
        agent._api_mode = None
    kwargs = getattr(agent, "_harness_kwargs", None)
    if isinstance(kwargs, dict):
        kwargs.pop("_base_url", None)
        kwargs.pop("_base_url_provider", None)
        kwargs.pop("_api_mode", None)


def _finish_model_switch(
    agent: Any,
    message: str,
    *,
    index: SessionIndex,
    session_id: str,
    rich: RichHistory,
    stash_path: Path | None,
    routing: routing_strategy_mod.RoutingState | None,
) -> None:
    """Persist session snapshot/stash after manual model switch and warn on routing."""
    explicit_save(agent)
    index.ensure(session_id)
    index.set_model(session_id, message)
    rich.save(stash_path)
    if routing_strategy_mod.warn_applies(routing):
        routing.set("off")
        print_plain(console, routing_strategy_mod.ROUTING_MANUAL_OFF_NOTE)
