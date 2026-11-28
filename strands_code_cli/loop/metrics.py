"""Turn-level session metrics, exit flushes, and auto-title generation."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from strands_code_cli.cost.cost_context import (
    MODEL_PRICING,
    usage_line,
)
from strands_code_cli.loop.pump import _drain_reported_cost
from strands_code_cli.model.model_switch import normalize_model_ref
from strands_code_cli.model.provider_id import provider_of
from strands_code_cli.policy.codeact import codeact_label
from strands_code_cli.session.session_index import SessionIndex
from strands_code_cli.ui.console import console
from strands_code_cli.ui.output import print_plain

logger = logging.getLogger(__name__)

TITLE_PROMPT = "Summarize this exchange in at most six words, plain words only: "
TITLE_WORDS = 6
TITLE_FALLBACK_WORDS = 8
TITLE_FALLBACK_CHARS = 60

_UNSET: Any = object()
"""Sentinel distinguishing an omitted reported_cost from explicit None."""


def explicit_save(agent: Any) -> None:
    """Overwrite ``snapshot_latest`` so a clean exit loses nothing.

    Per-message saves already cover kill-safety; this adds determinism on
    the exit path. Failures are logged, never raised.
    """
    manager = getattr(agent, "_session_manager", None)
    save = getattr(manager, "save_snapshot", None)
    if save is None:
        return
    try:
        asyncio.run(save(agent, is_latest=True))
    except Exception as exc:
        logger.warning("Explicit session save on exit failed: %s", exc)


def flush_memory(agent: Any) -> None:
    """Flush pending harness memory extractions so short runs lose nothing.

    Mirrors explicit_save exactly: guarded for test doubles, logged,
    never raised.
    """
    manager = getattr(agent, "memory_manager", None)
    flush = getattr(manager, "flush", None)
    if flush is None:
        return
    try:
        asyncio.run(flush())
    except Exception as exc:
        logger.warning("Memory flush on exit failed: %s", exc)


def _fallback_title(first_text: str) -> str:
    """First-ask truncation used when the model title call fails."""
    clipped = " ".join(first_text.split()[:TITLE_FALLBACK_WORDS])
    return clipped[:TITLE_FALLBACK_CHARS].strip() or "untitled"


def _maybe_auto_title(
    agent: Any, session_id: str, index: SessionIndex, first_text: str
) -> None:
    """Title once from the first exchange (D-04); a manual rename always wins.

    A cheap direct model call is attempted first; any failure falls back to
    first-ask truncation. ``update_title`` no-ops on user-renamed sessions.
    """
    title = _fallback_title(first_text)
    try:
        generate = getattr(getattr(agent, "model", None), "generate", None)
        if generate is None:
            raise AttributeError("agent exposes no direct model call")
        raw = generate(f"{TITLE_PROMPT}{first_text[:500]}")
        candidate = raw if isinstance(raw, str) else getattr(raw, "text", "") or ""
        words = candidate.split()
        if words:
            title = " ".join(words[:TITLE_WORDS])
    except Exception:
        pass  # fallback title stands
    title = title.replace("/", "-").replace("\\", "-")
    try:
        index.update_title(session_id, title)
    except (KeyError, ValueError) as exc:
        logger.warning("Auto-title skipped for session %s: %s", session_id, exc)


def _is_exclusive_usage_provider(model_id: str) -> bool:
    """True when ``inputTokens`` excludes cached read/write token counts."""
    lowered = model_id.lower()
    if lowered.startswith(("anthropic/", "bedrock/", "arn:")):
        return True
    return "/" not in lowered


def _safe_usage_dict(result: Any) -> dict[str, Any] | None:
    """Safely extract accumulated_usage mapping from SDK result metrics."""
    try:
        summary = result.metrics.get_summary()
        usage = summary.get("accumulated_usage") if isinstance(summary, dict) else None
    except Exception:
        return None
    return usage if isinstance(usage, dict) else None


def _resolve_total_input_tokens(
    current_model: str,
    raw_in: int,
    raw_out: int,
    cache_read: int,
    cache_write: int,
    total_tok: int,
) -> int:
    """Compute inclusive input tokens from SDK raw counts and cache tokens."""
    if cache_read == 0 and cache_write == 0:
        return raw_in
    exclusive = _is_exclusive_usage_provider(current_model)
    if total_tok > 0:
        is_bedrock = provider_of(normalize_model_ref(current_model)) == "bedrock"
        if raw_in + raw_out != total_tok or (
            exclusive and (raw_in < cache_read or is_bedrock)
        ):
            return raw_in + cache_read + cache_write
        return raw_in
    return raw_in + cache_read + cache_write if exclusive else raw_in


def _extract_prompt_usage(
    result: Any,
    current_model: str,
    raw_in: int,
    raw_out: int,
) -> tuple[int, int, int]:
    """Normalize ``(total_input_tokens, cache_read, cache_write)`` from SDK metrics."""
    usage = _safe_usage_dict(result)
    if usage is None:
        return (raw_in, 0, 0)
    try:
        cache_read = max(0, int(usage.get("cacheReadInputTokens", 0) or 0))
        cache_write = max(0, int(usage.get("cacheWriteInputTokens", 0) or 0))
        total_tok = int(usage.get("totalTokens", 0) or 0)
    except (TypeError, ValueError):
        return (raw_in, 0, 0)
    total_in = _resolve_total_input_tokens(
        current_model, raw_in, raw_out, cache_read, cache_write, total_tok
    )
    return (total_in, cache_read, cache_write)


def record_turn_metrics(
    result: Any,
    current_model: str,
    session_turns: list,
    model: Any = None,
    reported_cost: Any = _UNSET,
) -> str | None:
    """Append one per-turn token row; return the usage line when computable.

    Best-effort display only: doubles without metrics (tests, direct calls)
    yield None instead of raising.
    """
    from strands_code_agent.utils import get_response_metrics

    # Drain first: a failed turn must never bleed costs into the next turn.
    # An explicitly passed reported cost (including None) wins without
    # consulting the model, so drained side turns never re-drain a newer
    # agent; only the omitted case drains the serving model.
    reported = _drain_reported_cost(model) if reported_cost is _UNSET else reported_cost
    try:
        metrics = get_response_metrics(
            result, model_id=current_model, price_table=MODEL_PRICING
        )
        raw_in = int(metrics.get("input_tokens", 0))
        out_tok = int(metrics.get("output_tokens", 0))
    except Exception:
        return None
    in_tok, cache_read, cache_write = _extract_prompt_usage(
        result, current_model, raw_in, out_tok
    )
    row: dict[str, Any] = {
        "turn": len(session_turns) + 1,
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "model": current_model,
    }
    if cache_read > 0:
        row["cache_read_tokens"] = cache_read
    if cache_write > 0:
        row["cache_write_tokens"] = cache_write
    if reported is not None:
        row["reported_cost"] = reported
    session_turns.append(row)
    return usage_line(
        in_tok,
        out_tok,
        current_model,
        reported_cost=reported,
        cache_read_tokens=cache_read,
        cache_write_tokens=cache_write,
        model=model,
    )


def _announce_turn_usage(
    btw: Any,
    result: Any,
    current_model: str,
    session_turns: list,
    agent: Any,
    turn_interface: str,
    turn_interfaces: list,
) -> None:
    """Melt side-channel and main spend into the session total (D-15).

    Each completed btw turn records through the shared row shape —
    no btw-specific field, tag, or report branch. Consumed so an
    empty-retry never re-records.
    """
    for _, _, btw_result, btw_reported, side_model_id in btw.pending:
        btw_usage = record_turn_metrics(
            btw_result,
            side_model_id or current_model,
            session_turns,
            reported_cost=btw_reported,
        )
        if btw_usage is not None:
            print_plain(console, btw_usage, style="dim")
    btw.pending.clear()
    usage = record_turn_metrics(
        result,
        current_model,
        session_turns,
        model=getattr(agent, "model", None),
    )
    turn_interfaces.append(turn_interface)
    if usage is not None:
        print_plain(console, usage, style="dim")
    print_plain(console, codeact_label(turn_interface), style="dim")
