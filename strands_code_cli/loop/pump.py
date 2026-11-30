"""Parallel main/side pump for agent turns (LOOP-03, D-11).

The dual-future pump: the main turn plus at most one side agent run
under the single broker pump, with the cancel chooser, the
outliving-main handoff, and the boundary Q&A flush. The turn loop
(:mod:`strands_code_cli.loop.core`) enters through
:func:`_invoke_parallel`; the pump imports its turn-loop helpers
(poll, reap, chooser) from core at module level, so core reaches back
only through a deferred import (see :func:`_invoke_agent`).
"""

from __future__ import annotations

import logging
import queue
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from time import sleep
from typing import Any

from strands_code_cli.loop.btw import (
    BtwContext,
    append_btw_turn,
    register_btw_cancel,
    render_btw_cancelled,
    render_btw_error,
    unregister_btw_cancel,
)
from strands_code_cli.policy.monty import close_agent_repls
from strands_code_cli.policy.policy_gate import (
    TurnCancelled,
    gate_for,
    worker_cancelled,
)
from strands_code_cli.ui.choice import radio_choice
from strands_code_cli.ui.console import console
from strands_code_cli.ui.output import print_plain
from strands_code_cli.ui.stdin_guard import stdin_guard as gate_open

logger = logging.getLogger(__name__)

CANCEL_WINDOW_S = 5.0
"""Second-press window for two-press cancel (LOOP-04, D-13)."""

CANCEL_FIRST_PRESS = "Cancelling after the current step… press Ctrl-C again to confirm."
CANCEL_CONFIRMED = "Cancel confirmed — partial work kept."
CANCEL_STILL = "Still cancelling — graceful stop already requested; the current step finishes first."


def resolve_cancel_targets(choice: str | None) -> tuple[str, ...]:
    """Map a cancel-chooser answer to the cancel events to set (D-08)."""
    if choice == "main":
        return ("main",)
    if choice == "btw":
        return ("btw",)
    if choice == "both":
        return ("main", "btw")
    return ()


def ask_cancel_target() -> str | None:
    """Ask which worker to cancel; None fails closed (cancel nothing)."""
    try:
        with gate_open.hold():
            return radio_choice(
                "Cancel which?",
                (("main", "Main task"), ("btw", "Side answer"), ("both", "Both")),
            )
    except RuntimeError:
        return None  # no tty: fail closed, the turn continues


def _choose_cancel_targets() -> tuple[str, ...]:
    """Run the chooser; Ctrl-C inside escalates to both."""
    try:
        return resolve_cancel_targets(ask_cancel_target())
    except KeyboardInterrupt:
        return ("main", "btw")


def _poll_live(broker: Any) -> Any:
    """Next live approval request, skipping dead workers' (D-08, G-7-2 F-1)."""
    while True:
        req = broker.poll()
        if req is None:
            return None
        cancel = getattr(req, "cancel", None)
        if cancel is not None and cancel.is_set():
            req.abort()
            continue
        return req


def _drain_reported_cost(model: Any) -> float | None:
    """Reported turn spend from a cost-aware model, else None (fail soft)."""
    take = getattr(model, "take_reported_costs", None)
    if not callable(take):
        take = getattr(getattr(model, "model", None), "take_reported_costs", None)
        if not callable(take):
            return None
    try:
        from strands_code_cli.cost.reported_cost import sum_reported_costs

        return sum_reported_costs(take())
    except Exception:
        return None


def _cancel_agent_background_tasks(agent: Any) -> None:
    """Cancel outstanding background tasks on ``agent`` when supported."""
    cancel = getattr(agent, "cancel", None)
    if not callable(cancel):
        return
    try:
        cancel(cancel_background_tasks=True)
    except Exception as exc:  # noqa: BLE001 — best-effort cleanup
        logger.warning("Agent background cancel failed: %s", exc)


def _shutdown_agent(agent: Any) -> None:
    """Run ``agent.shutdown()`` at session exit when supported."""
    shutdown = getattr(agent, "shutdown", None)
    if not callable(shutdown):
        return
    try:
        shutdown()
    except Exception as exc:  # noqa: BLE001 — best-effort cleanup
        logger.warning("Agent shutdown failed: %s", exc)


def _teardown_btw_agent(btw_agent: Any) -> None:
    """Cancel background tasks, close REPLs, shut down, and unregister a side agent."""
    if btw_agent is None:
        return
    _cancel_agent_background_tasks(btw_agent)
    close_agent_repls(btw_agent)
    _shutdown_agent(btw_agent)
    gate = gate_for(btw_agent) or getattr(btw_agent, "_policy_gate", None)
    unregister = getattr(gate, "unregister_agent", None)
    if callable(unregister):
        try:
            unregister(btw_agent)
        except Exception as exc:  # noqa: BLE001 — best-effort cleanup
            logger.warning("Btw gate unregister failed: %s", exc)


def _message_text(message: Any) -> str:
    """Join the text blocks of one Strands message dict ("" when none)."""
    if not isinstance(message, dict):
        return ""
    parts = [
        block["text"]
        for block in message.get("content", []) or []
        if isinstance(block, dict) and isinstance(block.get("text"), str)
    ]
    return "\n".join(p for p in parts if p)


def _result_text(agent: Any, result: Any) -> str:
    """Best-effort text of one agent-turn result (revise/init consumers)."""
    if isinstance(result, str):
        return result
    text = getattr(result, "text", None)
    if isinstance(text, str) and text:
        return text
    found = _message_text(getattr(result, "message", None))
    if found:
        return found
    history = getattr(agent, "messages", None)
    if isinstance(history, list):
        for entry in reversed(history):
            if isinstance(entry, dict) and entry.get("role") == "assistant":
                found = _message_text(entry)
                if found:
                    return found
    return ""


def _consume_discarded_btw(future: Any) -> None:
    """Await a discarded pre-/clear side future quietly without propagating errors."""
    try:
        future.result()
    except Exception:  # noqa: BLE001 — discarded side result is intentionally ignored
        pass


def _finish_btw_turn(
    btw: BtwContext, btw_agent: Any, future: Any, question: str
) -> None:
    """Reap one side turn: hold its Q&A for the boundary flush."""
    from strands_code_cli.model.model_switch import model_id_of

    future_id = id(future)
    discard_futures = getattr(btw, "discard_futures", None)
    discarded = bool(discard_futures and future_id in discard_futures)
    try:
        if discarded:
            _consume_discarded_btw(future)
            return
        try:
            result = future.result()
        except Exception as exc:  # noqa: BLE001 — side failure must never fail the main turn
            if worker_cancelled(exc):
                render_btw_cancelled(question)
                return
            render_btw_error(question, exc)
            return
        side_model = getattr(btw_agent, "model", None)
        reported = _drain_reported_cost(side_model)
        side_model_id = model_id_of(side_model, "")
        btw.pending.append(
            (question, _result_text(btw_agent, result), result, reported, side_model_id)
        )
        btw.done = True
    finally:
        if discard_futures is not None:
            discard_futures.discard(future_id)
        _teardown_btw_agent(btw_agent)


_PUMP_RESUME = "resume"
"""Pump interrupt verdict: continue pumping (no unwinding cancel)."""

_PUMP_RAISE = "raise"
"""Pump interrupt verdict: ack and unwind for the cancel UX."""


def _invoke_parallel(
    agent: Any,
    text: Any,
    kwargs: dict,
    btw: BtwContext,
    broker: Any,
    cancel_event: threading.Event,
    both_running: threading.Event | None = None,
    side_pool: ThreadPoolExecutor | None = None,
) -> Any:
    """Run one main turn with a parallel /btw side channel (LOOP-03).

    The main turn runs on a turn-scoped pool while side agents run on
    the session side pool (one worker: at most one side agent at a
    time — further questions wait their turn), all driven from this
    (main) thread under one broker pump. A side run still going when
    the main turn ends is NOT joined: it stays attached to the
    session context (D-11 outliving-main) for the idle drain and the
    next turn's pump, which re-enters with the live future adopted.
    Completed Q&A flushes to history on the main thread before
    returning. Exactly one pump serves both futures; this never nests
    ``broker.pump`` and never calls :func:`_invoke_agent` recursively.

    ``both_running`` mirrors the side worker's lifetime for the turn
    SIGINT handler: set while a btw future runs, cleared otherwise.
    A Ctrl-C arriving with the side worker running opens the cancel
    chooser on this (main) thread — it must run here, inside the
    executor context, because unwinding first would park executor
    shutdown on still-uncancelled workers (and a no-choice answer
    resumes the pump, which is only possible before unwinding).

    ``side_pool`` is the session side executor (owned by
    :func:`run_loop`); None (direct calls, tests) builds an ad-hoc
    single-worker pool whose thread a live side rides to completion.

    Cancel aborts at step granularity (no thread preemption): model
    streams and approval waits abort promptly, but a synchronous tool
    step runs to completion — so the pump acknowledges the cancel
    before raising, while the pool-exit join waits out the step.
    """
    btw.cancel_targets = ()
    adopted = btw.detach_live()
    if adopted is not None:
        btw_agent, btw_future, btw_question = adopted
        btw.running.set()
        if both_running is not None:
            both_running.set()
    else:
        btw_future = None
        btw_question: str | None = None
        btw_agent: Any = None
    own_side_pool = None
    if side_pool is None:
        own_side_pool = ThreadPoolExecutor(max_workers=1)
        side_pool = own_side_pool
    try:
        return _pump_parallel(
            agent,
            text,
            kwargs,
            btw,
            broker,
            cancel_event,
            both_running,
            side_pool,
            btw_agent,
            btw_future,
            btw_question,
        )
    finally:
        if own_side_pool is not None:
            # Never join here: a live side rides this thread to
            # completion and the context reaps it (D-11 outliving).
            own_side_pool.shutdown(wait=False)


def _pump_reap_side(
    btw: BtwContext,
    broker: Any,
    btw_agent: Any,
    btw_future: Any,
    btw_question: str | None,
    both_running: threading.Event | None,
) -> tuple[Any, Any, str | None]:
    """Reap one completed side run; the caller adopts the cleared triple.

    Holds the finished Q&A for the boundary flush and unregisters
    the side cancel. The pump triple resets: the next loop pass
    spawns the following queued question, if any.

    Returns:
        The cleared ``(None, None, None)`` side triple.
    """
    _finish_btw_turn(btw, btw_agent, btw_future, btw_question or "")
    unregister_btw_cancel(broker)
    if both_running is not None:
        both_running.clear()
    return None, None, None


def _pump_attach_live(
    btw: BtwContext, btw_agent: Any, btw_future: Any, btw_question: str | None
) -> None:
    """Attach a live side run to the session context (D-11 outliving)."""
    btw.attach_live(btw_agent, btw_future, btw_question or "")


def _pump_spawn_next(
    btw: BtwContext,
    broker: Any,
    side_pool: ThreadPoolExecutor,
    both_running: threading.Event | None,
    btw_agent: Any,
    btw_future: Any,
    btw_question: str | None,
) -> tuple[Any, Any, str | None]:
    """Start one queued side run on the session pool (no-op when idle).

    Idle (nothing live, nothing queued) clears ``running`` and returns
    the triple unchanged — cleared only here (never at reap) so a
    submit landing mid-respawn still reads running. A failed build
    renders fenced and returns the triple unchanged, never failing
    the main turn.

    Returns:
        The ``(agent, future, question)`` side triple: the fresh run
        when one spawned, else the input triple unchanged.
    """
    try:
        question = btw.spawn_queue.get_nowait()
    except queue.Empty:
        # No side live, nothing queued: idle-side.
        # Cleared only here (never at reap) so a submit
        # landing mid-respawn still reads running.
        btw.running.clear()
        return btw_agent, btw_future, btw_question
    try:
        built_agent, prompt = btw.build(question)
    except Exception as exc:  # noqa: BLE001 — a failed spawn must never fail the main turn
        render_btw_error(question, exc)
        return btw_agent, btw_future, btw_question
    # Fresh event per side run: the session context outlives
    # turns, so the live run always owns a pristine signal.
    btw.cancel_event = threading.Event()
    btw_kwargs = (
        {"cancel_signal": btw.cancel_event}
        if hasattr(built_agent, "cancel_signal")
        else {}
    )
    btw_future = side_pool.submit(built_agent, prompt, **btw_kwargs)
    register_btw_cancel(broker, btw)
    btw.running.set()
    if both_running is not None:
        both_running.set()
    return built_agent, btw_future, question


def _pump_on_main_done(
    btw: BtwContext,
    broker: Any,
    side_pool: ThreadPoolExecutor,
    both_running: threading.Event | None,
    btw_agent: Any,
    btw_future: Any,
    btw_question: str | None,
) -> tuple[Any, Any, str | None]:
    """Settle side work when the main turn ends (D-11 outliving-main).

    Reaps a completed side, starts the next queued question so it
    runs across the idle gap, then returns WITHOUT waiting — the
    live side stays attached for the idle drain and the next turn's
    pump.

    Returns:
        The ``(agent, future, question)`` side triple after the
        reap/spawn pass.
    """
    if btw_future is not None and btw_future.done():
        btw_agent, btw_future, btw_question = _pump_reap_side(
            btw, broker, btw_agent, btw_future, btw_question, both_running
        )
    if btw_future is None:
        btw_agent, btw_future, btw_question = _pump_spawn_next(
            btw, broker, side_pool, both_running, btw_agent, btw_future, btw_question
        )
    return btw_agent, btw_future, btw_question


def _pump_service_side(
    btw: BtwContext,
    broker: Any,
    side_pool: ThreadPoolExecutor,
    both_running: threading.Event | None,
    btw_agent: Any,
    btw_future: Any,
    btw_question: str | None,
) -> tuple[Any, Any, str | None]:
    """One side-service pass: reap a done side, spawn when idle, poll approvals.

    Returns:
        The ``(agent, future, question)`` side triple after the pass.
    """
    if btw_future is not None and btw_future.done():
        btw_agent, btw_future, btw_question = _pump_reap_side(
            btw, broker, btw_agent, btw_future, btw_question, both_running
        )
    if btw_future is None:
        btw_agent, btw_future, btw_question = _pump_spawn_next(
            btw, broker, side_pool, both_running, btw_agent, btw_future, btw_question
        )
    if broker is not None:
        req = _poll_live(broker)
        if req is not None:
            req.run_prompt()
    else:
        sleep(0.005)
    return btw_agent, btw_future, btw_question


def _pump_drain_side_for_cancel(
    btw: BtwContext,
    broker: Any,
    both_running: threading.Event | None,
    btw_agent: Any,
    btw_future: Any,
    btw_question: str | None,
) -> None:
    """Hold the pump until the side answer lands (cancel-path hold only).

    Serves approvals while draining. A second interrupt stops
    everything rather than parking shutdown; the aborting side
    stays attached so the next turn reaps it instead of orphaning
    it.

    Raises:
        KeyboardInterrupt: On a second interrupt while draining.
    """
    try:
        while btw_future is not None and not btw_future.done():
            if broker is not None:
                req = _poll_live(broker)
                if req is not None:
                    req.run_prompt()
            else:
                sleep(0.005)
    except KeyboardInterrupt:
        # Second interrupt while draining: stop
        # everything rather than park shutdown; the
        # aborting side stays attached so the next
        # turn reaps it instead of orphaning it.
        btw.cancel_targets = ("main", "btw")
        btw.cancel_event.set()
        _cancel_agent_background_tasks(btw_agent)
        unregister_btw_cancel(broker)
        if btw_future is not None:
            _pump_attach_live(btw, btw_agent, btw_future, btw_question)
        if both_running is not None:
            both_running.clear()
        print_plain(console, CANCEL_FIRST_PRESS, style="yellow")
        raise


def flush_btw_history(agent: Any, btw: Any) -> None:
    """Idempotently append completed ``btw.pending`` Q&A turns into ``agent.messages``."""
    history = getattr(agent, "messages", None)
    pending = getattr(btw, "pending", None)
    if not isinstance(history, list) or not pending:
        return
    live_ids = {id(entry) for entry in pending}
    seen = getattr(btw, "_flushed_history_ids", None)
    if seen is None:
        seen = set()
        try:
            btw._flushed_history_ids = seen
        except (AttributeError, TypeError):
            pass
    else:
        seen.intersection_update(live_ids)
    for entry in pending:
        entry_id = id(entry)
        if entry_id in seen:
            continue
        question, answer, *_ = entry
        append_btw_turn(history, question, answer)
        seen.add(entry_id)


def _handle_single_worker_interrupt(
    btw: BtwContext,
    broker: Any,
    cancel_event: threading.Event,
    btw_agent: Any,
    btw_future: Any,
    btw_question: str | None,
    agent: Any,
) -> tuple[str, tuple[Any, Any, str | None]]:
    """Single-worker interrupt: clear stale targets and cancel both events."""
    btw.cancel_targets = ()
    cancel_event.set()
    _cancel_agent_background_tasks(agent)
    btw.cancel_event.set()
    _cancel_agent_background_tasks(btw_agent)
    unregister_btw_cancel(broker)
    return _PUMP_RAISE, (btw_agent, btw_future, btw_question)


def _apply_chosen_cancel_targets(
    targets: tuple[str, ...],
    btw: BtwContext,
    broker: Any,
    cancel_event: threading.Event,
    both_running: threading.Event | None,
    btw_agent: Any,
    btw_future: Any,
    btw_question: str | None,
    agent: Any,
) -> tuple[str, tuple[Any, Any, str | None]]:
    """Apply cancel-chooser targets and drain or attach the side run."""
    btw.cancel_targets = targets
    if "main" in targets:
        cancel_event.set()
        _cancel_agent_background_tasks(agent)
    if "btw" in targets:
        btw.cancel_event.set()
        _cancel_agent_background_tasks(btw_agent)
        unregister_btw_cancel(broker)
    if "main" not in targets:
        return _PUMP_RESUME, (btw_agent, btw_future, btw_question)
    if "btw" not in targets:
        _pump_drain_side_for_cancel(
            btw, broker, both_running, btw_agent, btw_future, btw_question
        )
        btw_agent, btw_future, btw_question = _pump_reap_side(
            btw, broker, btw_agent, btw_future, btw_question, both_running
        )
    else:
        if btw_future is not None:
            _pump_attach_live(btw, btw_agent, btw_future, btw_question)
        if both_running is not None:
            both_running.clear()
    return _PUMP_RAISE, (btw_agent, btw_future, btw_question)


def _pump_handle_interrupt(
    btw: BtwContext,
    broker: Any,
    cancel_event: threading.Event,
    both_running: threading.Event | None,
    btw_agent: Any,
    btw_future: Any,
    btw_question: str | None,
    agent: Any = None,
) -> tuple[str, tuple[Any, Any, str | None]]:
    """Route one pump-loop KeyboardInterrupt; the caller acts on the verdict."""
    if btw_future is None or btw_future.done():
        return _handle_single_worker_interrupt(
            btw, broker, cancel_event, btw_agent, btw_future, btw_question, agent
        )
    targets = _choose_cancel_targets()
    if not targets:
        return _PUMP_RESUME, (btw_agent, btw_future, btw_question)
    return _apply_chosen_cancel_targets(
        targets,
        btw,
        broker,
        cancel_event,
        both_running,
        btw_agent,
        btw_future,
        btw_question,
        agent,
    )


def _pump_collect_result(
    agent: Any, btw: BtwContext, broker: Any, main_future: Any
) -> Any:
    """Collect the main result, mapping worker cancels onto KeyboardInterrupt.

    Completed side Q&A flushes idempotently to history on the main thread
    even when the main turn raises or cancels.
    """
    try:
        try:
            result = main_future.result()
        except TurnCancelled:
            _cancel_agent_background_tasks(agent)
            btw.cancel_event.set()
            _cancel_agent_background_tasks(btw.live_agent)
            unregister_btw_cancel(broker)
            raise KeyboardInterrupt from None
        except Exception as exc:
            if not worker_cancelled(exc):
                raise
            _cancel_agent_background_tasks(agent)
            btw.cancel_event.set()
            _cancel_agent_background_tasks(btw.live_agent)
            unregister_btw_cancel(broker)
            raise KeyboardInterrupt from None
        return result
    finally:
        flush_btw_history(agent, btw)


def _pump_until_main_done(
    agent: Any,
    main_future: Any,
    btw: BtwContext,
    broker: Any,
    cancel_event: threading.Event,
    both_running: threading.Event | None,
    side_pool: ThreadPoolExecutor,
    btw_agent: Any,
    btw_future: Any,
    btw_question: str | None,
) -> tuple[Any, Any, str | None]:
    """Service approvals and side spawns until ``main_future`` completes."""
    while True:
        try:
            if main_future.done():
                if btw_future is None and btw.spawn_queue.empty():
                    return btw_agent, btw_future, btw_question
                return _pump_on_main_done(
                    btw,
                    broker,
                    side_pool,
                    both_running,
                    btw_agent,
                    btw_future,
                    btw_question,
                )
            btw_agent, btw_future, btw_question = _pump_service_side(
                btw,
                broker,
                side_pool,
                both_running,
                btw_agent,
                btw_future,
                btw_question,
            )
        except KeyboardInterrupt:
            action, (btw_agent, btw_future, btw_question) = _pump_handle_interrupt(
                btw,
                broker,
                cancel_event,
                both_running,
                btw_agent,
                btw_future,
                btw_question,
                agent=agent,
            )
            if action == _PUMP_RESUME:
                continue
            print_plain(console, CANCEL_FIRST_PRESS, style="yellow")
            raise


def _pump_parallel(
    agent: Any,
    text: str,
    kwargs: dict,
    btw: BtwContext,
    broker: Any,
    cancel_event: threading.Event,
    both_running: threading.Event | None,
    side_pool: ThreadPoolExecutor,
    btw_agent: Any,
    btw_future: Any,
    btw_question: str | None,
) -> Any:
    """Dual-future pump body (see :func:`_invoke_parallel`)."""
    pump = broker.pump(cancel_event) if broker is not None else nullcontext()
    with pump:
        with ThreadPoolExecutor(max_workers=1) as turn_pool:
            main_future = turn_pool.submit(agent, text, **kwargs)
            try:
                btw_agent, btw_future, btw_question = _pump_until_main_done(
                    agent,
                    main_future,
                    btw,
                    broker,
                    cancel_event,
                    both_running,
                    side_pool,
                    btw_agent,
                    btw_future,
                    btw_question,
                )
                if btw_future is not None:
                    # Outliving-main: the side keeps running past the turn
                    # boundary; the idle drain and the next turn's pump
                    # reap it from the session context.
                    _pump_attach_live(btw, btw_agent, btw_future, btw_question)
                return _pump_collect_result(agent, btw, broker, main_future)
            finally:
                flush_btw_history(agent, btw)
                if both_running is not None:
                    both_running.clear()
