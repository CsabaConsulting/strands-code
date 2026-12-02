"""Pre-turn and side-spawn routing hooks for the REPL loop."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import strands_code_cli.routing.core as routing_mod
import strands_code_cli.routing.questions as routing_questions_mod
import strands_code_cli.routing.strategy as routing_strategy_mod
import strands_code_cli.routing.transports as routing_transports_mod
from strands_code_cli.cost.cost_context import estimate_messages_tokens
from strands_code_cli.dispatch.attachments import inspect_turn_attachments
from strands_code_cli.loop.history import RichHistory, apply_model_action
from strands_code_cli.loop.metrics import explicit_save
from strands_code_cli.model.model_switch import scoped_base_url
from strands_code_cli.model.resolve import (
    apply_switch,
    effective_api_mode_for,
    resolve_harness_model,
)
from strands_code_cli.session.session_index import SessionIndex
from strands_code_cli.ui.console import console
from strands_code_cli.ui.output import print_plain

logger = logging.getLogger(__name__)

_emitted_chain_skip_notes: set[str] = set()
"""D-03 skip notes already printed this session (tests reset by attribute)."""


def _record_routing_event(
    routing_events: list | None,
    *,
    strategy: routing_strategy_mod.RoutingStrategy,
    side: bool,
    model: str,
    effort: str,
    model_confidence: float | None,
    effort_confidence: float | None,
    tie_break: bool,
    engine: str,
    decision_engine: str,
    usage: tuple[int, int, float | None],
    held: bool,
) -> None:
    """Append one routing event for a decided ask (None list skips).

    The record carries the 1-based ask number, the side flag, the
    serving (or picked) model plus routed effort and confidences, the
    tie-break marker, the producing (or failed) engine, the
    decision-call token pair plus reported cost, the held marker, and
    the decision model id behind ``decision_engine`` for /cost
    pricing. Held asks record the serving model with empty effort and
    no confidences.
    """
    if routing_events is None:
        return
    routing_events.append(
        {
            "ask": len(routing_events) + 1,
            "side": side,
            "model": model,
            "effort": effort,
            "model_confidence": model_confidence,
            "effort_confidence": effort_confidence,
            "tie_break": tie_break,
            "engine": engine,
            "decision_engine": decision_engine,
            "input_tokens": usage[0],
            "output_tokens": usage[1],
            "decision_cost": usage[2],
            "held": held,
            "decision_model": routing_strategy_mod.decision_model_for(
                strategy, decision_engine
            ),
        }
    )


def _record_held_event(
    routing_events: list | None,
    *,
    strategy: routing_strategy_mod.RoutingStrategy,
    side: bool,
    current_model: str,
    engine: str,
    decision_engine: str,
    usage: tuple[int, int, float | None] = (0, 0, None),
) -> None:
    """Append a standardized held routing event keeping ``current_model``."""
    _record_routing_event(
        routing_events,
        strategy=strategy,
        side=side,
        model=current_model,
        effort="",
        model_confidence=None,
        effort_confidence=None,
        tie_break=False,
        engine=engine,
        decision_engine=decision_engine,
        usage=usage,
        held=True,
    )


def _emit_chain_skip_notes(strategy: routing_strategy_mod.RoutingStrategy) -> None:
    """Print each listed-but-keyless engine note once per session (D-03).

    The ``skip_notes`` knob alone governs: notes print even under
    ``quiet``. Already-emitted notes stay silent.
    """
    if not strategy.engine.skip_notes:
        return
    for note in routing_strategy_mod.chain_skip_notes(strategy):
        if note not in _emitted_chain_skip_notes:
            _emitted_chain_skip_notes.add(note)
            print_plain(console, note)


def _signal_turn_outcome(
    turn_outcome: dict[str, Any] | None, context_tokens: int
) -> dict[str, Any]:
    """Extract warm-cache and bounded escalation metadata from turn_outcome."""
    if turn_outcome is None:
        return {
            "warm_cache": False,
            "prev_model": None,
            "prev_effort": None,
            "prev_turn_failed": False,
            "consecutive_failures": 0,
        }
    return {
        "warm_cache": routing_questions_mod.is_warm_prefix_cache(
            turn_outcome.get("last_turn_monotonic"), context_tokens
        ),
        "prev_model": turn_outcome.get("prev_model"),
        "prev_effort": turn_outcome.get("prev_effort"),
        "prev_turn_failed": bool(turn_outcome.get("prev_turn_failed", False)),
        "consecutive_failures": int(turn_outcome.get("consecutive_failures", 0)),
    }


def _note_cost_context(
    signals: routing_mod.RoutingTurnSignals | None,
) -> tuple[int, bool]:
    """Extract (context_tokens, warm) for format_routed_line()."""
    if signals is None:
        return (0, False)
    return (signals.context_tokens, signals.warm_cache)


def _build_main_turn_signals(
    agent: Any,
    ask_text: str,
    raw_text: str | None,
    scan_attachments: bool,
    turn_outcome: dict[str, Any] | None = None,
) -> routing_mod.RoutingTurnSignals:
    """Compute zero-file-read attachment, context-size, and escalation signals."""
    raw_ask = ask_text if raw_text is None else raw_text
    attach = inspect_turn_attachments(raw_ask, scan_attachments=scan_attachments)
    messages = getattr(agent, "messages", None)
    msg_list = list(messages) if isinstance(messages, (list, tuple)) else []
    history_tokens = estimate_messages_tokens(msg_list)
    estimated = history_tokens + len(ask_text) // 4 + attach.estimated_text_tokens
    return routing_mod.RoutingTurnSignals(
        needs_images=attach.has_images,
        needs_documents=attach.has_documents,
        estimated_tokens=estimated,
        context_tokens=history_tokens,
        **_signal_turn_outcome(turn_outcome, history_tokens),
    )


def _build_side_turn_signals(
    history: list | None,
    question: str,
    turn_outcome: dict[str, Any] | None = None,
) -> routing_mod.RoutingTurnSignals:
    """Compute context and escalation signals for /btw side spawns."""
    msg_list = list(history) if isinstance(history, (list, tuple)) else []
    history_tokens = estimate_messages_tokens(msg_list)
    estimated = history_tokens + len(question) // 4
    return routing_mod.RoutingTurnSignals(
        needs_images=False,
        needs_documents=False,
        estimated_tokens=estimated,
        context_tokens=history_tokens,
        **_signal_turn_outcome(turn_outcome, history_tokens),
    )


def _decide_routed_pick(
    strategy: routing_strategy_mod.RoutingStrategy,
    current_model: str,
    ask_text: str,
    routing: routing_strategy_mod.RoutingState | None,
    routing_events: list | None,
    *,
    signals: routing_mod.RoutingTurnSignals | None = None,
) -> tuple[
    routing_strategy_mod.RoutingPick | None, str, tuple[int, int, float | None], str
]:
    """Run the routing decision, holding current on any failure (D-08).

    A decide exception or a None pick records a held event and prints
    the hold note; a pause-detail pick also pauses routing for the
    turn. History is untouched on every hold path.

    Returns:
        The ``(pick, engine, usage, detail)`` tuple; ``pick`` is None
        exactly when the ask held.
    """
    try:
        pick, engine, usage, detail = routing_mod.decide(
            strategy,
            current_model=current_model,
            side=False,
            ask=ask_text,
            signals=signals,
        )
    except Exception as exc:  # noqa: BLE001 — pricing/validation failure holds, never kills
        logger.warning("Routing decision failed (%s); holding %s", exc, current_model)
        _record_held_event(
            routing_events,
            strategy=strategy,
            side=False,
            current_model=current_model,
            engine="decide",
            decision_engine="decide",
        )
        print_plain(
            console,
            routing_questions_mod.format_hold_line(
                current=current_model, detail="decide failed"
            ),
        )
        return None, "decide", (0, 0, None), "decide failed"
    if pick is None:
        if routing is not None and routing_mod.is_pause_detail(detail):
            routing.pause()
        _record_held_event(
            routing_events,
            strategy=strategy,
            side=False,
            current_model=current_model,
            engine=engine,
            decision_engine=engine,
            usage=usage,
        )
        print_plain(
            console,
            routing_questions_mod.format_hold_line(
                current=current_model, detail=detail
            ),
        )
        return None, engine, usage, detail
    return pick, engine, usage, detail


def _load_active_strategy() -> routing_strategy_mod.RoutingStrategy | None:
    """Load the routing strategy, returning None when invalid or unconfigured."""
    try:
        strategy = routing_strategy_mod.load_strategy()
    except ValueError:
        return None
    if strategy is None or not strategy.candidates:
        return None
    return strategy


def _validate_effort_for_pick(
    pick: routing_strategy_mod.RoutingPick,
    strategy: routing_strategy_mod.RoutingStrategy,
    current_model: str,
) -> bool:
    """Return True when ``pick.effort`` satisfies ``strategy.candidates`` gate."""
    try:
        return bool(routing_mod.validate_routed_effort(pick, strategy.candidates))
    except Exception as exc:  # noqa: BLE001 — gate failure holds, never kills
        logger.warning("Routed effort gate failed (%s); holding %s", exc, current_model)
        return False


def _active_effort_of(agent: Any) -> str | None:
    """Return the active routed effort recorded on ``agent`` (None when unset)."""
    val = getattr(agent, "_active_effort", None)
    return val if isinstance(val, str) and val else None


def _set_active_effort(agent: Any, effort: str | None) -> None:
    """Record or clear the active routed effort on ``agent``."""
    try:
        agent._active_effort = effort
    except (AttributeError, TypeError):
        pass


def _resolve_side_routed_model(
    pick: routing_strategy_mod.RoutingPick,
    kwargs: dict[str, Any],
) -> Any | None:
    """Resolve a side-channel target model with scoped base URL metadata."""
    try:
        side_base_url = scoped_base_url(
            kwargs.get("_base_url"),
            kwargs.get("_base_url_provider"),
            pick.model,
        )
        return resolve_harness_model(
            pick.model,
            pick.model,
            effort=pick.effort,
            base_url=side_base_url,
            api_mode=effective_api_mode_for(
                pick.model,
                base_url=side_base_url,
                api_mode=kwargs.get("_api_mode"),
            ),
        )
    except Exception:  # noqa: BLE001 — resolve failure holds to the live model
        return None


def _decide_side_pick(
    strategy: routing_strategy_mod.RoutingStrategy,
    question: str,
    current_model: str,
    routing: routing_strategy_mod.RoutingState | None,
    routing_events: list | None,
    *,
    signals: routing_mod.RoutingTurnSignals | None = None,
) -> tuple[
    routing_strategy_mod.RoutingPick | None, str, tuple[int, int, float | None], str
]:
    """Run one side-channel routing decision, recording a held event on miss/failure."""
    try:
        pick, engine, usage, detail = routing_mod.decide(
            strategy,
            current_model=current_model,
            side=True,
            ask=question,
            signals=signals,
        )
    except Exception:  # noqa: BLE001 — side holds stay silent on the live model
        _record_held_event(
            routing_events,
            strategy=strategy,
            side=True,
            current_model=current_model,
            engine="decide",
            decision_engine="decide",
        )
        return None, "decide", (0, 0, None), ""
    if pick is None:
        if routing is not None and routing_mod.is_pause_detail(detail):
            routing.pause()
        _record_held_event(
            routing_events,
            strategy=strategy,
            side=True,
            current_model=current_model,
            engine=engine,
            decision_engine=engine,
            usage=usage,
        )
        return None, engine, usage, detail
    return pick, engine, usage, detail


def _route_side_spawn(
    question: str,
    kwargs: dict,
    live_model: Any,
    current_model: str,
    routing: routing_strategy_mod.RoutingState | None,
    routing_events: list | None,
    *,
    history: list | None = None,
    turn_outcome: dict[str, Any] | None = None,
) -> None:
    """One spawn-time side decision mutating the replayed kwargs (D-04)."""
    if routing is not None and not routing.is_on():
        return
    strategy = _load_active_strategy()
    if strategy is None:
        return
    if routing is not None and routing.is_paused():
        _record_held_event(
            routing_events,
            strategy=strategy,
            side=True,
            current_model=current_model,
            engine="paused",
            decision_engine="paused",
        )
        return
    kwargs["model"] = live_model
    signals = _build_side_turn_signals(history, question, turn_outcome=turn_outcome)
    pick, engine, usage, detail = _decide_side_pick(
        strategy,
        question,
        current_model,
        routing,
        routing_events,
        signals=signals,
    )
    if pick is None or not _apply_side_pick(
        pick, strategy, kwargs, current_model, engine, usage, routing_events
    ):
        return
    _record_routing_event(
        routing_events,
        strategy=strategy,
        side=True,
        model=pick.model,
        effort=pick.effort,
        model_confidence=pick.model_confidence,
        effort_confidence=pick.effort_confidence,
        tie_break=pick.tie_break,
        engine=engine,
        decision_engine=engine,
        usage=usage,
        held=False,
    )
    if not strategy.quiet:
        context_tokens, warm = _note_cost_context(signals)
        print_plain(
            console,
            routing_questions_mod.format_routed_line(
                model=pick.model,
                effort=pick.effort,
                model_confidence=pick.model_confidence,
                effort_confidence=pick.effort_confidence,
                tie_break=pick.tie_break,
                truncated=routing_transports_mod.TRUNCATION_MARKER in detail,
                prev_model=current_model,
                ask=question,
                side=True,
                context_tokens=context_tokens,
                warm=warm,
            ),
            style="dim",
        )


def _apply_side_pick(
    pick: routing_strategy_mod.RoutingPick,
    strategy: routing_strategy_mod.RoutingStrategy,
    kwargs: dict[str, Any],
    current_model: str,
    engine: str,
    usage: tuple[int, int, float | None],
    routing_events: list | None,
) -> bool:
    """Validate effort and resolve side model when model or effort changes."""
    if pick.model == current_model and pick.effort == _active_effort_of(
        kwargs.get("_parent_agent")
    ):
        return True
    if not _validate_effort_for_pick(pick, strategy, current_model):
        _record_held_event(
            routing_events,
            strategy=strategy,
            side=True,
            current_model=current_model,
            engine=engine,
            decision_engine=engine,
            usage=usage,
        )
        return False
    routed = _resolve_side_routed_model(pick, kwargs)
    if routed is None:
        _record_held_event(
            routing_events,
            strategy=strategy,
            side=True,
            current_model=current_model,
            engine="resolve",
            decision_engine=engine,
            usage=usage,
        )
        return False
    kwargs["model"] = routed
    kwargs["effort"] = pick.effort
    return True


def _hold_main_pick(
    routing_events: list | None,
    *,
    strategy: routing_strategy_mod.RoutingStrategy,
    current_model: str,
    event_engine: str,
    decision_engine: str,
    usage: tuple[int, int, float | None],
    detail: str,
) -> None:
    """Record a held main-turn routing event and print the formatted hold line."""
    _record_held_event(
        routing_events,
        strategy=strategy,
        side=False,
        current_model=current_model,
        engine=event_engine,
        decision_engine=decision_engine,
        usage=usage,
    )
    print_plain(
        console,
        routing_questions_mod.format_hold_line(current=current_model, detail=detail),
    )


def _apply_same_model_effort(
    agent: Any,
    pick: routing_strategy_mod.RoutingPick,
    strategy: routing_strategy_mod.RoutingStrategy,
    current_model: str,
    engine: str,
    usage: tuple[int, int, float | None],
    routing_events: list | None,
) -> bool:
    """Apply a same-model routed effort change directly on ``agent.model`` (D-01)."""
    if not _validate_effort_for_pick(pick, strategy, current_model):
        logger.warning(
            "Routed effort %r unsupported by %s; holding %s",
            pick.effort,
            pick.model,
            current_model,
        )
        _hold_main_pick(
            routing_events,
            strategy=strategy,
            current_model=current_model,
            event_engine=engine,
            decision_engine=engine,
            usage=usage,
            detail=f"effort {pick.effort!r} unsupported by {pick.model}",
        )
        return False
    try:
        apply_switch(agent, pick.model, pick.model, effort=pick.effort)
    except Exception as exc:  # noqa: BLE001 — switch-first: live model untouched
        logger.warning(
            "Same-model effort resolve failed (%s); holding %s", exc, current_model
        )
        _hold_main_pick(
            routing_events,
            strategy=strategy,
            current_model=current_model,
            event_engine="resolve",
            decision_engine=engine,
            usage=usage,
            detail="resolve failed",
        )
        return False
    _set_active_effort(agent, pick.effort)
    return True


def _apply_routed_pick(
    agent: Any,
    pick: routing_strategy_mod.RoutingPick,
    strategy: routing_strategy_mod.RoutingStrategy,
    current_model: str,
    rich: RichHistory | None,
    index: SessionIndex,
    session_id: str,
    stash_path: Path | None,
    engine: str,
    usage: tuple[int, int, float | None],
    routing_events: list | None,
) -> tuple[str, bool]:
    """Validate and apply a cross-model routed pick; holds stay on current."""
    if not _validate_effort_for_pick(pick, strategy, current_model):
        logger.warning(
            "Routed effort %r unsupported by %s; holding %s",
            pick.effort,
            pick.model,
            current_model,
        )
        _hold_main_pick(
            routing_events,
            strategy=strategy,
            current_model=current_model,
            event_engine=engine,
            decision_engine=engine,
            usage=usage,
            detail=f"effort {pick.effort!r} unsupported by {pick.model}",
        )
        return (current_model, False)
    try:
        resolved_id, _reply = apply_model_action(
            agent,
            pick.model,
            turn_running=False,
            current_model=current_model,
            rich=rich,
            effort=pick.effort,
        )
    except Exception as exc:  # noqa: BLE001 — switch-first: history untouched
        logger.warning("Routed switch failed (%s); holding %s", exc, current_model)
        resolved_id = None
    if resolved_id is not None:
        # FENCE (G-08-1): routed picks apply in memory only and
        # never persist the global default (routing re-decides
        # every ask; only explicit /model choices persist).
        current_model = pick.model
        explicit_save(agent)
        index.ensure(session_id)
        index.set_model(session_id, current_model)
        if rich is not None and stash_path is not None:
            rich.save(stash_path)
        _set_active_effort(agent, pick.effort)
        return (current_model, True)
    _hold_main_pick(
        routing_events,
        strategy=strategy,
        current_model=current_model,
        event_engine="resolve",
        decision_engine=engine,
        usage=usage,
        detail="resolve failed",
    )
    return (current_model, False)


def _apply_pick_for_turn(
    agent: Any,
    pick: routing_strategy_mod.RoutingPick,
    strategy: routing_strategy_mod.RoutingStrategy,
    current_model: str,
    rich: RichHistory | None,
    index: SessionIndex,
    session_id: str,
    stash_path: Path | None,
    engine: str,
    usage: tuple[int, int, float | None],
    routing_events: list | None,
) -> tuple[str, bool]:
    """Apply cross-model or same-model effort changes for one pre-turn pick (D-01)."""
    if pick.model != current_model:
        return _apply_routed_pick(
            agent,
            pick,
            strategy,
            current_model,
            rich,
            index,
            session_id,
            stash_path,
            engine,
            usage,
            routing_events,
        )
    if pick.effort == _active_effort_of(agent):
        return (current_model, True)
    ok = _apply_same_model_effort(
        agent,
        pick,
        strategy,
        current_model,
        engine,
        usage,
        routing_events,
    )
    return (current_model, ok)


def _print_routed_note(
    strategy: routing_strategy_mod.RoutingStrategy,
    pick: routing_strategy_mod.RoutingPick,
    detail: str,
    prev_model: str,
    ask_text: str,
    *,
    signals: routing_mod.RoutingTurnSignals | None = None,
) -> None:
    """Print the one routed-ask transcript line (suppressed under quiet)."""
    if strategy.quiet:
        return
    context_tokens, warm = _note_cost_context(signals)
    try:
        routed_line = routing_questions_mod.format_routed_line(
            model=pick.model,
            effort=pick.effort,
            model_confidence=pick.model_confidence,
            effort_confidence=pick.effort_confidence,
            tie_break=pick.tie_break,
            truncated=routing_transports_mod.TRUNCATION_MARKER in detail,
            prev_model=prev_model,
            ask=ask_text,
            context_tokens=context_tokens,
            warm=warm,
        )
    except Exception as exc:  # noqa: BLE001 — a failed note must not kill the turn
        logger.warning("Routed note failed (%s); switch stands", exc)
    else:
        print_plain(console, routed_line, style="dim")


def _route_pre_turn(
    agent: Any,
    *,
    current_model: str,
    ask_text: str,
    rich: RichHistory | None,
    index: SessionIndex,
    session_id: str,
    stash_path: Path | None,
    routing: routing_strategy_mod.RoutingState | None = None,
    routing_events: list | None = None,
    raw_text: str | None = None,
    scan_attachments: bool = True,
    turn_outcome: dict[str, Any] | None = None,
) -> str:
    """Pre-turn routing hook: decide, switch, note; returns the model id."""
    if routing is not None and not routing.is_on():
        return current_model
    try:
        strategy = routing_strategy_mod.load_strategy()
    except ValueError as exc:
        logger.warning("Routing disabled for this ask: %s", exc)
        print_plain(console, f"Routing disabled ({exc}).")
        return current_model
    if strategy is None or not strategy.candidates:
        return current_model
    _emit_chain_skip_notes(strategy)
    if routing is not None:
        routing.resume()  # a new ask attempts fresh; pause covers one ask
    signals = _build_main_turn_signals(
        agent,
        ask_text,
        raw_text,
        scan_attachments,
        turn_outcome=turn_outcome,
    )
    pick, engine, usage, detail = _decide_routed_pick(
        strategy,
        current_model,
        ask_text,
        routing,
        routing_events,
        signals=signals,
    )
    if pick is None:
        return current_model
    prev_model = current_model
    current_model, applied = _apply_pick_for_turn(
        agent,
        pick,
        strategy,
        current_model,
        rich,
        index,
        session_id,
        stash_path,
        engine,
        usage,
        routing_events,
    )
    if applied:
        _record_routing_event(
            routing_events,
            strategy=strategy,
            side=False,
            model=pick.model,
            effort=pick.effort,
            model_confidence=pick.model_confidence,
            effort_confidence=pick.effort_confidence,
            tie_break=pick.tie_break,
            engine=engine,
            decision_engine=engine,
            usage=usage,
            held=False,
        )
        _print_routed_note(
            strategy,
            pick,
            detail,
            prev_model,
            ask_text,
            signals=signals,
        )
    return current_model


def _init_routing_state() -> routing_strategy_mod.RoutingState:
    """Boot the session routing toggle: on when a strategy configures, else off."""
    try:
        boot_strategy = routing_strategy_mod.load_strategy()
    except ValueError as exc:
        logger.warning("Routing disabled: %s", exc)
        print_plain(console, f"Routing disabled ({exc}).")
        boot_strategy = None
    return routing_strategy_mod.RoutingState(
        initial=(
            "on" if boot_strategy is not None and boot_strategy.candidates else "off"
        )
    )
