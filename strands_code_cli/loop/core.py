"""Minimal REPL loop: prompt, synchronous agent turn, clean exit."""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import monotonic
from typing import Any

from prompt_toolkit import PromptSession
from prompt_toolkit.history import FileHistory, History, InMemoryHistory

import strands_code_cli.loop.history as loop_history_mod
import strands_code_cli.loop.metrics as loop_metrics_mod
import strands_code_cli.loop.routing_hook as loop_routing_mod
import strands_code_cli.routing.strategy as routing_strategy_mod
from strands_code_cli.dispatch.attachments import (
    discover_workspace_files,
    prepare_turn_prompt,
)
from strands_code_cli.dispatch.core import dispatch
from strands_code_cli.dispatch.memory_cmd import apply_approved_proposal
from strands_code_cli.dispatch.review import ReviewTurnPayload
from strands_code_cli.loop.btw import (
    BTW_IDLE_APPROVAL,
    BtwContext,
    BtwQueue,
    append_btw_turn,
    build_btw_agent,
    render_btw_dropped,
    unregister_btw_cancel,
)
from strands_code_cli.loop.history import (
    RichHistory,
    _clear_agent_base_url_on_provider_change,
    _finish_model_switch,
    _turn_appended_empty,
)
from strands_code_cli.loop.memory_review import (
    _drain_revise_rounds,
    _make_arm_revise,
    _print_review_lines,
    _reload_changed_memory,
    consume_init_turn,
    review_memory_queue,
)
from strands_code_cli.loop.metrics import (
    _announce_turn_usage,
    _maybe_auto_title,
)
from strands_code_cli.loop.pump import (
    CANCEL_CONFIRMED,
    CANCEL_FIRST_PRESS,
    CANCEL_STILL,
    CANCEL_WINDOW_S,
    _cancel_agent_background_tasks,
    _finish_btw_turn,
    _poll_live,
    _result_text,
    _shutdown_agent,
    _teardown_btw_agent,
)
from strands_code_cli.loop.routing_hook import _init_routing_state
from strands_code_cli.loop.steering import (
    SteeringSlot,
    SteeringState,
    register_steering_hook,
    start_steering_reader,
)
from strands_code_cli.memory.memory_file import (
    load_memory,
    memory_banner,
    memory_section_names,
)
from strands_code_cli.memory.memory_modes import (
    MEMORY_FACT_DIR,
    CurateQueue,
    InitState,
    MemoryModeState,
    ReviseState,
    seed_promotion_seen,
)
from strands_code_cli.model.history import prepare_resumed_history
from strands_code_cli.model.model_switch import (
    UNARY_TOOL_MODE_NOTE,
    model_id_of,
    normalize_model_ref,
    supports_streaming_tools,
)
from strands_code_cli.model.provider_config import ProviderConfig
from strands_code_cli.model.provider_id import provider_of
from strands_code_cli.platform_io import (
    APP_CONFIG_DIR_NAME,
    ensure_private_dir,
    refuse_symlink,
)
from strands_code_cli.policy.codeact import (
    CodeactState,
    CodeactStint,
    default_repl_handle,
    resolve_initial_interface,
    resolve_turn_interface,
    restore_after_turn,
    shape_turn_text,
    swap_for_code_turn,
)
from strands_code_cli.policy.diff_gate import DEFAULT_MODE as DEFAULT_DIFF_MODE
from strands_code_cli.policy.diff_gate import DiffModeState
from strands_code_cli.policy.mode import PLAN_PREFIX, ModeState
from strands_code_cli.policy.monty import close_agent_repls
from strands_code_cli.policy.policy_gate import (
    TurnCancelled,
    broker_for,
    gate_for,
    gate_open,
    worker_cancelled,
)
from strands_code_cli.session.session_index import SessionIndex, rich_stash_path
from strands_code_cli.ui.console import console, sanitize_display
from strands_code_cli.ui.output import output_context, print_plain

logger = logging.getLogger(__name__)


def _history() -> History:
    """Reply history backed by a file; in-memory when the cache dir is unusable.

    History holds typed asks (T-01-03): the cache dir and file get the same
    0o700 treatment as the session/index dirs, with ancestor symlink refusal.
    """
    import os

    try:
        import platformdirs

        cache = ensure_private_dir(
            Path(platformdirs.user_cache_dir(APP_CONFIG_DIR_NAME)),
            "cache dir",
            mode=0o700,
            max_ancestors=1,
        )
        history_file = cache / "repl_history"
        refuse_symlink(history_file, "REPL history", max_ancestors=1)
        history_file.touch(exist_ok=True)
        os.chmod(history_file, 0o600)
        return FileHistory(str(history_file))
    except Exception as exc:  # best-effort history must never block the loop
        logger.warning("Falling back to in-memory REPL history: %s", exc)
        return InMemoryHistory()


def _new_turn_outcome() -> dict[str, Any]:
    """Return initial Turn-1 outcome metadata for warm-cache and escalation routing."""
    return {
        "last_turn_monotonic": None,
        "prev_model": None,
        "prev_effort": None,
        "prev_turn_failed": False,
        "consecutive_failures": 0,
    }


def _reset_turn_outcome(
    turn_outcome: dict[str, Any] | None, *, clear_prev_model: bool
) -> None:
    """Reset failure/cache counters on /clear or manual /model switch."""
    if turn_outcome is None:
        return
    turn_outcome["last_turn_monotonic"] = None
    turn_outcome["prev_turn_failed"] = False
    turn_outcome["consecutive_failures"] = 0
    if clear_prev_model:
        turn_outcome["prev_model"] = None
        turn_outcome["prev_effort"] = None
    elif turn_outcome.get("prev_model") is not None:
        turn_outcome["prev_effort"] = None


def _record_turn_outcome(
    turn_outcome: dict[str, Any] | None,
    *,
    agent: Any,
    current_model: str,
    failed: bool,
) -> None:
    """Record completed or failed main-turn routing outcome metadata."""
    if turn_outcome is None:
        return
    turn_outcome["prev_model"] = current_model
    turn_outcome["prev_effort"] = loop_routing_mod._active_effort_of(agent)
    turn_outcome["prev_turn_failed"] = failed
    if failed:
        turn_outcome["consecutive_failures"] = (
            int(turn_outcome.get("consecutive_failures", 0)) + 1
        )
    else:
        turn_outcome["consecutive_failures"] = 0
        turn_outcome["last_turn_monotonic"] = time.monotonic()


def _snapshot_turn_outcome(
    turn_outcome: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Return a read-only shallow snapshot of turn_outcome, or None."""
    if turn_outcome is None:
        return None
    return dict(turn_outcome)


def _btw_context_for(
    agent: Any,
    *,
    routing: routing_strategy_mod.RoutingState | None = None,
    routing_events: list | None = None,
    turn_outcome: dict[str, Any] | None = None,
) -> BtwContext:
    """Session side-channel state closing over the parent factory kwargs."""
    parent_kwargs = dict(getattr(agent, "_harness_kwargs", {}) or {})
    live_model = getattr(agent, "model", None)
    if live_model is not None:
        parent_kwargs["model"] = live_model

    holder: dict[str, Any] = {}

    def _build(question: str) -> tuple[Any, list]:
        history = getattr(agent, "messages", None) or []
        kwargs = dict(parent_kwargs)
        live = getattr(agent, "model", None)
        if live is not None:
            kwargs["model"] = live
        for attr in ("_base_url", "_base_url_provider", "_api_mode"):
            val = getattr(agent, attr, None)
            if val is None:
                kwargs.pop(attr, None)
            else:
                kwargs[attr] = val
        kwargs["_parent_agent"] = agent
        btw = holder.get("btw")
        if btw is not None and btw.has_live:
            return build_btw_agent(kwargs, list(history), question)
        if live is not None:
            loop_routing_mod._route_side_spawn(
                question,
                kwargs,
                live,
                model_id_of(live, "?"),
                routing,
                routing_events,
                history=list(history),
                turn_outcome=_snapshot_turn_outcome(turn_outcome),
            )
        return build_btw_agent(kwargs, list(history), question)

    context = BtwContext(
        spawn_queue=BtwQueue(),
        build=_build,
        cancel_event=threading.Event(),
        pending=[],
    )
    holder["btw"] = context
    return context


def _set_gate_mode(agent: Any, mode_name: str) -> None:
    gate = gate_for(agent)
    if gate is not None:
        gate.set_mode(mode_name)


def _bind_gate_turn(agent: Any, turn_id: str) -> None:
    gate = gate_for(agent)
    if gate is not None:
        gate.bind_turn(turn_id)


def _invoke_single_worker(
    agent: Any,
    text: Any,
    kwargs: dict[str, Any],
    broker: Any,
    cancel_event: threading.Event,
) -> Any:
    """Invoke a non-btw agent on a single worker thread under the broker pump."""
    assert broker is not None
    with broker.pump(cancel_event):
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(agent, text, **kwargs)
            try:
                while not future.done():
                    req = _poll_live(broker)
                    if req is not None:
                        req.run_prompt()
                try:
                    return future.result()
                except TurnCancelled:
                    raise KeyboardInterrupt from None
                except Exception as exc:
                    if not worker_cancelled(exc):
                        raise
                    raise KeyboardInterrupt from None
            except KeyboardInterrupt:
                cancel_event.set()
                _cancel_agent_background_tasks(agent)
                raise


def _invoke_agent(
    agent: Any,
    text: Any,
    cancel_event: threading.Event,
    *,
    btw: BtwContext | None = None,
    both_running: threading.Event | None = None,
    side_pool: ThreadPoolExecutor | None = None,
) -> Any:
    """Run one turn, handing the caller-owned cancel event to SDK agents."""
    broker = broker_for(agent)
    if broker is None and btw is None:
        if hasattr(agent, "cancel_signal"):
            return agent(text, cancel_signal=cancel_event)
        return agent(text)
    kwargs = {"cancel_signal": cancel_event} if hasattr(agent, "cancel_signal") else {}
    if broker is not None:
        broker.register_cancel("main", cancel_event)
    try:
        if btw is not None:
            # Deferred: pump.py owns the dual-future pump and imports its
            # core helpers at module level, so this edge goes the other
            # way to keep the package acyclic.
            from strands_code_cli.loop.pump import _invoke_parallel

            return _invoke_parallel(
                agent, text, kwargs, btw, broker, cancel_event, both_running, side_pool
            )
        return _invoke_single_worker(agent, text, kwargs, broker, cancel_event)
    finally:
        if broker is not None:
            broker.unregister_cancel("main")


async def _poll_idle_approvals(broker: Any) -> str:
    """Broker-poll arm of the idle race: returns once one waits."""
    while True:
        await asyncio.sleep(0.05)
        if broker.has_pending:
            return "APPROVAL"


async def _race_idle_episode(session: Any, broker: Any, buf: str) -> tuple[str, str]:
    """One prompt-vs-broker race; the loser is cancelled and settled."""
    import asyncio

    async def _prompt_arm() -> tuple[str, Any]:
        try:
            return ("line", await session.prompt_async("> ", default=buf))
        except asyncio.CancelledError:
            raise
        except BaseException as exc:
            return ("error", exc)

    prompt_task = asyncio.ensure_future(_prompt_arm())
    poll_task = asyncio.ensure_future(_poll_idle_approvals(broker))
    done, pending = await asyncio.wait(
        {prompt_task, poll_task}, return_when=asyncio.FIRST_COMPLETED
    )
    for task in pending:
        task.cancel()
        try:
            await task
        except BaseException:
            pass
    if prompt_task in done:
        kind, payload = prompt_task.result()
        if kind == "error":
            raise payload
        return ("line", payload)
    return ("approval", session.default_buffer.text)


def _run_idle_episode(session: Any, broker: Any, buf: str) -> tuple[str, str]:
    """Run one idle episode on a fresh loop; the loop never nests."""
    import asyncio

    loop = asyncio.new_event_loop()
    try:
        asyncio.set_event_loop(loop)
        return loop.run_until_complete(_race_idle_episode(session, broker, buf))
    finally:
        try:
            loop.close()
        finally:
            asyncio.set_event_loop(None)


def _idle_prompt_multiplexed(
    session: Any, broker: Any, btw: BtwContext, *, initial_buf: str = ""
) -> str:
    """Idle prompt multiplexed against the broker queue (D-11 primary, E)."""
    if broker is None or not hasattr(session, "prompt_async"):
        if initial_buf:
            try:
                return session.prompt("> ", default=initial_buf)
            except TypeError:
                pass
        return session.prompt("> ")
    buf = initial_buf
    while True:
        kind, text = _run_idle_episode(session, broker, buf)
        if kind == "line":
            return text
        buf = text
        req = _poll_live(broker)
        if req is None:
            continue
        try:
            req.run_prompt()
        except KeyboardInterrupt:
            req.abort()
            btw.cancel_event.set()
            continue


def _reap_done_idle_btw(
    agent: Any,
    btw: BtwContext,
    broker: Any,
    current_model: str,
    session_turns: list,
) -> None:
    """Flush a finished outliving side run into history and turn metrics."""
    taken = btw.take_done_live()
    if taken is None:
        return
    side_agent, future, question = taken
    before = len(btw.pending)
    _finish_btw_turn(btw, side_agent, future, question)
    unregister_btw_cancel(broker)
    delivered = btw.pending[before:]
    del btw.pending[before:]
    history = getattr(agent, "messages", None)
    for answered, body, result, reported, side_model_id in delivered:
        if isinstance(history, list):
            append_btw_turn(history, answered, body)
        usage = loop_metrics_mod.record_turn_metrics(
            result,
            side_model_id or current_model,
            session_turns,
            reported_cost=reported,
        )
        if usage is not None:
            print_plain(console, usage, style="dim")


def _drain_idle_btw(
    agent: Any,
    btw: BtwContext,
    broker: Any,
    current_model: str,
    session_turns: list,
    *,
    from_exit: bool = False,
) -> None:
    """Idle-boundary btw delivery (D-11 multiplex + bounded-wait remnant)."""
    _reap_done_idle_btw(agent, btw, broker, current_model, session_turns)
    if broker is not None and btw.has_live and broker.has_pending:
        if not btw.approval_announced and not from_exit:
            print_plain(console, BTW_IDLE_APPROVAL)
            btw.approval_announced = True
    elif broker is None or not broker.has_pending:
        btw.approval_announced = False


def _note_dropped_side(btw: BtwContext, broker: Any) -> None:
    """Exit-path note: name a live side run before it is cancelled."""
    if not btw.has_live:
        return
    waiting = broker is not None and broker.has_pending
    render_btw_dropped(btw.live_question or "", waiting)


def _handle_turn_cancel(
    agent: Any,
    session_id: str,
    index: SessionIndex,
    cancel_event: threading.Event,
    armed_at: float | None,
    *,
    target: str = "main",
) -> float | None:
    """Two-press cancel state machine (LOOP-04, D-13/D-15/D-16)."""
    cancel_event.set()
    if target == "main":
        _cancel_agent_background_tasks(agent)
    now = monotonic()
    confirmed = armed_at is not None and (now - armed_at) <= CANCEL_WINDOW_S
    if confirmed:
        line = CANCEL_CONFIRMED
    elif armed_at is not None:
        line = CANCEL_STILL
    else:
        line = CANCEL_FIRST_PRESS
    if target != "main":
        line = f"[{target}] {line}"
    print_plain(console, line, style="yellow")
    loop_metrics_mod.explicit_save(agent)
    index.ensure(session_id)
    return None if confirmed else now


def _make_turn_sigint_handler(
    cancel_event: threading.Event,
    prev: Any,
    *,
    both_running: threading.Event | None = None,
) -> Any:
    """SIGINT handler for the duration of one turn (LOOP-04)."""

    def _handler(signum: Any, frame: Any) -> None:
        if both_running is None or not both_running.is_set():
            cancel_event.set()
        if callable(prev):
            prev(signum, frame)
        elif prev == signal.SIG_DFL:
            signal.default_int_handler(signum, frame)

    return _handler


def _steering_slot_for(agent: Any) -> SteeringSlot:
    """Session slot for the steering hook: reuse build_agent's, else register."""
    slot = getattr(agent, "_steering_slot", None)
    if isinstance(slot, SteeringSlot):
        return slot
    return register_steering_hook(agent)


def skill_match_note(skills: Any, text: str) -> str | None:
    """Echo line confirming a typed slash head matched a loaded skill."""
    stripped = text.strip()
    if not stripped.startswith("/") or skills is None:
        return None
    head = stripped.partition(" ")[0]
    entry = skills.resolve(head[1:])
    if entry is None or entry.shadowed:
        return None
    return f"Matched skill '{entry.namespaced}' — {entry.description}"


_INPUT_LINE = "line"
_INPUT_SKIP = "skip"
_INPUT_EXIT = "exit"


def _read_turn_input(
    session: PromptSession,
    broker: Any,
    btw: BtwContext,
    boundary_template: str | None,
    *,
    initial_buf: str = "",
) -> tuple[str, str]:
    """Read one turn input: armed revise template or the idle prompt."""
    try:
        if boundary_template is not None:
            text = boundary_template
        else:
            with output_context():
                text = _idle_prompt_multiplexed(
                    session, broker, btw, initial_buf=initial_buf
                )
    except KeyboardInterrupt:
        return _INPUT_SKIP, ""
    except EOFError:
        return _INPUT_EXIT, ""
    if not text.strip():
        return _INPUT_SKIP, ""
    return _INPUT_LINE, text


def _dispatch_turn_input(
    agent: Any,
    text: str,
    boundary_template: str | None,
    revise_state: ReviseState,
    session_id: str,
    index: SessionIndex,
    mode: ModeState,
    current_model: str,
    session_turns: list,
    skills: Any,
    harness_skills_refresh: Callable[[], str | None],
    memory_mode: MemoryModeState,
    curate_queue: CurateQueue,
    init_state: InitState,
    routing: routing_strategy_mod.RoutingState | None,
    routing_events: list | None,
    interface: CodeactState,
    stint: CodeactStint,
    diff_mode: DiffModeState | None = None,
) -> tuple[str, str | None, str]:
    """Dispatch one turn input through the router."""
    if boundary_template is not None:
        action, message = "agent", boundary_template
        text = f"/memory revise {revise_state.section} {revise_state.instruction}"
    else:
        codeact_before = interface.interface
        try:
            action, message = dispatch(
                text,
                session_id=session_id,
                index=index,
                mode=mode,
                current_model=current_model,
                agent=agent,
                session_turns=session_turns,
                skills=skills,
                harness_skills_refresh=harness_skills_refresh,
                memory_mode=memory_mode,
                curate=curate_queue,
                revise=revise_state,
                init=init_state,
                routing=routing,
                routing_events=routing_events,
                interface=interface,
                diff_mode=diff_mode,
            )
        except ValueError as exc:
            return "reply", sanitize_display(exc), text
        if action == "reply" and interface.interface != codeact_before:
            stint.reset()
    return action, message, text


def _emit_skill_match_note(skills: Any, action: str, text: str) -> None:
    """Echo the accept line when a typed slash head matched a skill (D-13)."""
    if action == "agent":
        match_note = skill_match_note(skills, text)
        if match_note is not None:
            print_plain(console, match_note)


def _reset_btw_on_clear(btw: BtwContext | None) -> None:
    """Wipe completed, queued, and in-flight side-channel state on /clear."""
    if btw is None:
        return
    btw.pending.clear()
    btw.drain_spawn_queue()
    btw.done = False
    btw.cancel_targets = ()
    btw.approval_announced = False
    if btw.has_live:
        btw.discard_futures.add(id(btw.live_future))
        btw.cancel_event.set()
        _cancel_agent_background_tasks(btw.live_agent)
    else:
        btw.running.clear()


def _handle_reply_action(
    agent: Any,
    message: str | None,
    mode: ModeState,
    text: str,
    session_id: str,
    index: SessionIndex,
    rich: RichHistory,
    stash_path: Path | None,
    *,
    btw: BtwContext | None = None,
    turn_outcome: dict[str, Any] | None = None,
) -> None:
    """Serve one router reply: print, re-sync the gate, flush on mutation."""
    if message:
        print_plain(console, message)
    _set_gate_mode(agent, mode.mode)
    head = text.strip().partition(" ")[0].lower()
    if head in ("/compact", "/clear"):
        if head == "/clear":
            _reset_btw_on_clear(btw)
            _reset_turn_outcome(turn_outcome, clear_prev_model=True)
        loop_metrics_mod.explicit_save(agent)
        loop_metrics_mod.flush_memory(agent)
        index.ensure(session_id)
        rich.reset()
        rich.save(stash_path)


def _install_turn_sigint_handler(
    cancel_event: threading.Event, both_running: threading.Event | None
) -> Any:
    """Install the turn SIGINT handler on the main thread."""
    if threading.current_thread() is threading.main_thread():
        prev_sigint = signal.getsignal(signal.SIGINT)
        signal.signal(
            signal.SIGINT,
            _make_turn_sigint_handler(
                cancel_event, prev_sigint, both_running=both_running
            ),
        )
        return prev_sigint
    return None


def _compose_agent_text(message: str | None, text: str, mode: ModeState) -> str:
    """Coalesce the composed message over raw text; plan mode prefixes read-only."""
    agent_text = message if message is not None else text
    if mode.mode == "plan":
        agent_text = f"{PLAN_PREFIX}\n\n{agent_text}"
    return agent_text


def _report_turn_error(exc: Exception) -> None:
    """Report a turn-level provider/model failure cleanly without aborting session."""
    print_plain(
        console,
        f"Turn failed ({type(exc).__name__}): {exc}",
        style="red",
    )
    if "tool use in streaming mode" in str(exc):
        print_plain(
            console,
            "This model needs non-streaming tool use — "
            "/model to switch to a supported model.",
            style="red",
        )


def _flush_pending_btw_usage(
    btw: BtwContext, current_model: str, session_turns: list
) -> None:
    """Record completed btw.pending metrics into session_turns and clear them."""
    if not btw.pending:
        return
    for _, _, btw_result, btw_reported, side_model_id in btw.pending:
        btw_usage = loop_metrics_mod.record_turn_metrics(
            btw_result,
            side_model_id or current_model,
            session_turns,
            reported_cost=btw_reported,
        )
        if btw_usage is not None:
            print_plain(console, btw_usage, style="dim")
    btw.pending.clear()


def _handle_turn_attempt_exception(
    exc: BaseException,
    btw: BtwContext,
    current_model: str,
    session_turns: list,
) -> None:
    """Flush completed side usage and re-raise cancellations or report errors."""
    _flush_pending_btw_usage(btw, current_model, session_turns)
    if isinstance(exc, (KeyboardInterrupt, TurnCancelled)):
        raise exc
    if worker_cancelled(exc):
        raise KeyboardInterrupt from None
    if isinstance(exc, Exception):
        _report_turn_error(exc)
        return
    raise exc


def _run_turn_attempts(
    agent: Any,
    agent_text: Any,
    turn_id: str,
    cancel_event: threading.Event,
    btw: BtwContext,
    both_running: threading.Event | None,
    side_pool: ThreadPoolExecutor,
    current_model: str,
    session_turns: list,
    turn_interface: str,
    turn_interfaces: list,
) -> tuple[Any, bool, int, int]:
    """Run one turn's invoke attempts with a single empty-output retry."""
    history = getattr(agent, "messages", None)
    before = len(history) if isinstance(history, list) else 0
    attempts = 0
    result = None
    failed = False
    while True:
        attempts += 1
        try:
            result = _invoke_agent(
                agent,
                agent_text,
                cancel_event,
                btw=btw,
                both_running=both_running,
                side_pool=side_pool,
            )
        except BaseException as exc:
            _handle_turn_attempt_exception(exc, btw, current_model, session_turns)
            failed = True
            break
        _announce_turn_usage(
            btw,
            result,
            current_model,
            session_turns,
            agent,
            turn_interface,
            turn_interfaces,
        )
        history = getattr(agent, "messages", None)
        if (
            attempts >= 2
            or not isinstance(history, list)
            or not _turn_appended_empty(before, history)
        ):
            break
        del history[before:]
        logger.info("Empty turn response; retrying once.")
    return result, failed, attempts, before


def _drop_armed_on_failure(revise_state: ReviseState, init_state: InitState) -> None:
    """Drop armed revise/init rounds when the turn failed (fresh arm next turn)."""
    if revise_state.armed:
        revise_state.disarm()
        print_plain(console, "Revise round dropped — the turn failed.")
    if init_state.armed:
        init_state.disarm()
        print_plain(console, "Init draft dropped — the turn failed.")


def _consume_followup_rounds(
    agent: Any,
    result: Any,
    revise_state: ReviseState,
    init_state: InitState,
    curate_queue: CurateQueue,
    cancel_event: threading.Event,
    session_turns: list,
    current_model: str,
    mode: ModeState,
    turn_interface: str,
    turn_interfaces: list,
) -> None:
    """Drain armed revise/init follow-up rounds after a successful turn."""
    if revise_state.armed:
        _drain_revise_rounds(
            agent,
            result,
            revise_state,
            cancel_event,
            session_turns,
            current_model,
            mode,
            turn_interface=turn_interface,
            turn_interfaces=turn_interfaces,
            invoke_fn=_invoke_agent,
            curate_queue=curate_queue,
        )
    if init_state.armed:
        init_reply = consume_init_turn(
            _result_text(agent, result), init_state, curate_queue
        )
        print_plain(console, init_reply)


def _finish_successful_turn(
    agent: Any,
    before: int,
    attempts: int,
) -> None:
    """Close a successful turn (harness owns automatic context compaction)."""
    history = getattr(agent, "messages", None)
    if (
        attempts == 2
        and isinstance(history, list)
        and _turn_appended_empty(before, history)
    ):
        print_plain(
            console,
            "No response content — the model returned empty twice.",
            style="dim",
        )


def _print_skill_warnings(skills: Any) -> None:
    """Print skill-index load warnings (bad manifests stay visible)."""
    for warning in skills.warnings:
        print_plain(console, warning, style="yellow")


def _load_initial_toggles(
    codeact: str | None, agent: Any
) -> tuple[CodeactState, DiffModeState, MemoryModeState]:
    """Load session-sticky codeact, diff, and memory modes once from ProviderConfig."""
    try:
        saved = ProviderConfig.load()
    except ValueError:
        logger.warning("Ignoring tampered provider config; using toggle defaults.")
        saved = ProviderConfig()
    interface = CodeactState(initial=resolve_initial_interface(codeact, saved.codeact))
    existing_diff = getattr(agent, "_diff_mode", None)
    if isinstance(existing_diff, DiffModeState):
        diff_mode = existing_diff
    else:
        diff_mode = DiffModeState(initial=saved.diff_mode or DEFAULT_DIFF_MODE)
    memory_mode = MemoryModeState(initial=saved.memory_mode or "curate")
    return interface, diff_mode, memory_mode


def _warn_if_no_streaming_tools(current_model: str) -> None:
    """Print a concise note when the opening model uses Bedrock unary tool mode."""
    normalized = normalize_model_ref(current_model)
    if provider_of(normalized) == "bedrock" and not supports_streaming_tools(
        normalized
    ):
        print_plain(
            console,
            UNARY_TOOL_MODE_NOTE.format(model_id=current_model),
            style="dim",
        )


def _enter_session_pump(broker: Any, session_cancel: threading.Event) -> Any:
    """Enter the session broker pump across idle gaps (None without a broker)."""
    session_pump = broker.pump(session_cancel) if broker is not None else None
    if session_pump is not None:
        session_pump.__enter__()
    return session_pump


def _handle_turn_cancel_path(
    agent: Any,
    session_id: str,
    index: SessionIndex,
    cancel_event: threading.Event,
    btw: BtwContext,
    cancel_armed_at: float | None,
    revise_state: ReviseState,
    init_state: InitState,
) -> float | None:
    """Run the per-target cancel UX after a turn interrupt (D-08)."""
    if revise_state.armed:
        revise_state.disarm()
        print_plain(console, "Revise round dropped — interrupted, memory unchanged.")
    if init_state.armed:
        init_state.disarm()
        print_plain(console, "Init draft dropped — interrupted, memory unchanged.")
    targets = getattr(btw, "cancel_targets", None) or ("main",)
    armed_snapshot = cancel_armed_at
    for target in targets:
        event = btw.cancel_event if target == "btw" else cancel_event
        cancel_armed_at = _handle_turn_cancel(
            agent, session_id, index, event, armed_snapshot, target=target
        )
    return cancel_armed_at


def _restore_turn_handlers(prev_sigint: Any, reader: Any, slot: Any) -> None:
    """Restore the pre-turn SIGINT disposition, stop the reader, clear the slot."""
    if prev_sigint is not None:
        signal.signal(signal.SIGINT, prev_sigint)
    if reader is not None:
        reader.stop()
    slot.state = None


def _finish_turn(
    mode: ModeState,
    cancelled: bool,
    titled: bool,
    agent: Any,
    session_id: str,
    index: SessionIndex,
    text: str,
    *,
    note_plan: bool = True,
) -> bool:
    """Close the turn: note plan proposals, auto-title once per session."""
    if note_plan and not cancelled and mode.mode == "plan":
        mode.note_plan_proposed()
    if not titled:
        titled = True
        _maybe_auto_title(agent, session_id, index, text)
    return titled


def _make_skill_words_getter(skills: Any) -> Callable[[], list[tuple[str, str]]]:
    from strands_code_cli.memory.skills import BUILTIN_SLASH_HEADS

    def _skill_words() -> list[tuple[str, str]]:
        words = [(head, f"/{head}") for head in sorted(BUILTIN_SLASH_HEADS)]
        words.extend(
            (entry.name, f"/{entry.namespaced}")
            for entry in skills.list_entries()
            if not entry.shadowed
        )
        return words

    return _skill_words


def _make_harness_skills_refresher(
    agent: Any, skills: Any, btw_session: BtwContext
) -> Callable[[], str | None]:
    def _refresh_harness_skills() -> str | None:
        plugin = getattr(agent, "_skills_plugin", None)
        if plugin is None:
            return None
        if btw_session.has_live:
            return "model registry refresh deferred — side answer running"
        plugin.set_available_skills(skills.discover_plugin_sources())
        return None

    return _refresh_harness_skills


def _compose_turn_inputs(
    *,
    review_turn: bool,
    message: Any,
    text: str,
    mode: ModeState,
    turn_interface: str,
) -> tuple[str, str]:
    if review_turn:
        return (message.prompt_text, message.routing_ask)
    return (
        shape_turn_text(turn_interface, _compose_agent_text(message, text, mode)),
        text,
    )


def _handle_prefill_or_reply(
    *,
    action: str,
    agent: Any,
    message: Any,
    mode: ModeState,
    text: str,
    session_id: str,
    index: SessionIndex,
    rich: RichHistory,
    stash_path: Path | None,
    btw: BtwContext | None = None,
    turn_outcome: dict[str, Any] | None = None,
) -> str:
    if action == "prefill":
        return str(message or "")
    _handle_reply_action(
        agent,
        message,
        mode,
        text,
        session_id,
        index,
        rich,
        stash_path,
        btw=btw,
        turn_outcome=turn_outcome,
    )
    return ""


def _set_review_read_only(agent: Any, active: bool, enter: bool) -> None:
    if not active:
        return
    gate = gate_for(agent)
    if gate is None:
        return
    fn = gate.enter_read_only if enter else gate.exit_read_only
    fn(agent)


def _is_review_turn(action: str, message: Any) -> bool:
    """True when dispatched turn is a pre-collected /review payload."""
    return action == "review" and isinstance(message, ReviewTurnPayload)


def _run_routed_attachment_turn(
    agent: Any,
    *,
    text: str,
    agent_text: str,
    routing_ask: str,
    scan_attachments: bool,
    turn_id: str,
    cancel_event: threading.Event,
    btw_session: BtwContext,
    both_running: threading.Event,
    side_pool: ThreadPoolExecutor,
    current_model: str,
    session_turns: list,
    turn_interface: str,
    turn_interfaces: list,
    mode: ModeState,
    revise_state: ReviseState,
    init_state: InitState,
    curate_queue: CurateQueue,
    index: SessionIndex,
    session_id: str,
    rich: RichHistory,
    stash_path: Path | None,
    routing: routing_strategy_mod.RoutingState | None,
    routing_events: list,
    turn_outcome: dict[str, Any] | None = None,
) -> tuple[str, bool]:
    """Run routing, resolve attachments post-routing, invoke agent, and consume follow-ups."""
    current_model = loop_routing_mod._route_pre_turn(
        agent,
        current_model=current_model,
        ask_text=routing_ask,
        rich=rich,
        index=index,
        session_id=session_id,
        stash_path=stash_path,
        routing=routing,
        routing_events=routing_events,
        raw_text=text,
        scan_attachments=scan_attachments,
        turn_outcome=_snapshot_turn_outcome(turn_outcome),
    )
    turn_prompt, attach_err = prepare_turn_prompt(
        text,
        agent_text,
        current_model=current_model,
        scan_attachments=scan_attachments,
    )
    if attach_err is not None or turn_prompt is None:
        print_plain(
            console,
            attach_err or "Attachment resolution cancelled the turn.",
        )
        return current_model, False
    result, failed, attempts, before = _run_turn_attempts(
        agent,
        turn_prompt,
        turn_id,
        cancel_event,
        btw_session,
        both_running,
        side_pool,
        current_model,
        session_turns,
        turn_interface,
        turn_interfaces,
    )
    if failed:
        _drop_armed_on_failure(revise_state, init_state)
        _record_turn_outcome(
            turn_outcome, agent=agent, current_model=current_model, failed=True
        )
        return current_model, False
    _consume_followup_rounds(
        agent,
        result,
        revise_state,
        init_state,
        curate_queue,
        cancel_event,
        session_turns,
        current_model,
        mode,
        turn_interface,
        turn_interfaces,
    )
    _finish_successful_turn(agent, before, attempts)
    _record_turn_outcome(
        turn_outcome, agent=agent, current_model=current_model, failed=False
    )
    return current_model, True


def _exit_session_pump(
    session_pump: Any, session_cancel: threading.Event | None, broker: Any
) -> None:
    """Signal session cancel and exit the session pump before joining side workers."""
    if session_cancel is not None:
        session_cancel.set()
    unregister_btw_cancel(broker)
    if session_pump is not None:
        session_pump.__exit__(None, None, None)


def _close_loop_session(
    agent: Any,
    btw: BtwContext,
    broker: Any,
    current_model: str,
    session_turns: list,
    side_pool: ThreadPoolExecutor,
    session_pump: Any,
    index: SessionIndex,
    session_id: str,
    stint: Any = None,
    session_cancel: threading.Event | None = None,
) -> None:
    """Drain side work and persist the session at loop exit."""
    _drain_idle_btw(agent, btw, broker, current_model, session_turns, from_exit=True)
    _note_dropped_side(btw, broker)
    live_btw_agent = btw.live_agent if btw.has_live else None
    if btw.has_live:
        btw.cancel_event.set()
        _cancel_agent_background_tasks(live_btw_agent)
    _exit_session_pump(session_pump, session_cancel, broker)
    interrupted = False
    try:
        try:
            side_pool.shutdown(wait=True)
        except KeyboardInterrupt:
            interrupted = True
            side_pool.shutdown(wait=False)
            raise
    finally:
        _cancel_agent_background_tasks(agent)
        loop_metrics_mod.explicit_save(agent)
        loop_metrics_mod.flush_memory(agent)
        close_agent_repls(agent)
        if stint is not None:
            stint.close()
        _shutdown_agent(agent)
        if live_btw_agent is not None:
            _teardown_btw_agent(live_btw_agent)
            btw.detach_live()
        index.ensure(session_id)
        if not interrupted:
            print_plain(console, "Session saved.", style="dim")


def _run_boundary_memory_review(
    memory_snapshot: Any,
    promotion_seen: set[str],
    curate_queue: CurateQueue,
    memory_mode: MemoryModeState,
    _arm_revise_from_review: Callable[[Any, str], str],
) -> Any:
    """Reload changed memory files, sweep facts, and prompt curate review."""
    memory_snapshot = _reload_changed_memory(memory_snapshot)
    curate_queue.sweep_promotions(
        MEMORY_FACT_DIR,
        promotion_seen,
        skip_sections=memory_section_names(memory_snapshot.agent_text),
    )
    try:
        review_lines = review_memory_queue(
            curate_queue,
            memory_mode,
            apply_approved_proposal,
            on_revise=_arm_revise_from_review,
        )
    except (OSError, ValueError) as exc:
        review_lines = [f"Memory review skipped — write failed: {exc}"]
    _print_review_lines(review_lines)
    return memory_snapshot


def _handle_model_switch_action(
    agent: Any,
    action: str,
    message: str | None,
    *,
    current_model: str,
    rich: RichHistory,
    index: SessionIndex,
    session_id: str,
    stash_path: Path | None,
    routing: routing_strategy_mod.RoutingState | None,
    turn_outcome: dict[str, Any] | None = None,
) -> str:
    """Apply a user-confirmed /model switch and return the updated model id."""
    if action == "model" and message is not None:
        try:
            resolved_id, reply = loop_history_mod.apply_model_action(
                agent,
                message,
                turn_running=False,
                current_model=current_model,
                rich=rich,
            )
        except Exception as exc:  # noqa: BLE001 — a failed switch must not kill the session
            print_plain(console, f"Model switch failed ({exc}); session unchanged.")
            return current_model
        print_plain(console, reply)
        if resolved_id is not None:
            current_model = message
            loop_routing_mod._set_active_effort(agent, None)
            _clear_agent_base_url_on_provider_change(agent, message)
            _reset_turn_outcome(turn_outcome, clear_prev_model=False)
            try:
                ProviderConfig.load().save_model_choice(message)
            except ValueError as exc:
                logger.warning("Model choice not persisted: %s", exc)
            _finish_model_switch(
                agent,
                current_model,
                index=index,
                session_id=session_id,
                rich=rich,
                stash_path=stash_path,
                routing=routing,
            )
    return current_model


def _boot_loop_session(
    agent: Any,
    *,
    session_id: str,
    index: SessionIndex,
    model_id: str | None,
    codeact: str | None,
) -> dict[str, Any]:
    """Initialize REPL skills, prompt session, toggles, history, and side pump."""
    from strands_harness.defaults import DEFAULT_MODEL

    from strands_code_cli.memory.skills import SkillIndex
    from strands_code_cli.ui.completer import build_completer

    print_plain(console, f"Session {session_id} — Ctrl-D to exit.", style="dim")
    skills = SkillIndex()
    _print_skill_warnings(skills)
    memory_snapshot = load_memory()
    print_plain(console, memory_banner(memory_snapshot))

    session: PromptSession = PromptSession(
        history=_history(),
        completer=build_completer(
            _make_skill_words_getter(skills), discover_workspace_files
        ),
    )
    mode = ModeState()
    interface, diff_mode, memory_mode = _load_initial_toggles(codeact, agent)
    stint = CodeactStint(cwd=os.getcwd())
    default_repl = default_repl_handle(agent)
    routing = _init_routing_state()
    curate_queue = CurateQueue()
    promotion_seen: set[str] = seed_promotion_seen(MEMORY_FACT_DIR)
    revise_state = ReviseState()
    init_state = InitState()
    boundary_revise: dict[str, Any] = {"template": None}
    current_model = model_id or ProviderConfig.load().model or DEFAULT_MODEL
    _warn_if_no_streaming_tools(current_model)
    stash_path = rich_stash_path(index.root, session_id)
    rich = RichHistory.load(stash_path)
    prepare_resumed_history(
        agent, current_model, rich, stash_path, prior_model=index.model_of(session_id)
    )
    index.set_model(session_id, current_model)
    _set_gate_mode(agent, mode.mode)
    routing_events: list = []
    turn_outcome = _new_turn_outcome()
    broker = broker_for(agent)
    session_cancel = threading.Event()
    session_pump = _enter_session_pump(broker, session_cancel)
    btw_session = _btw_context_for(
        agent,
        routing=routing,
        routing_events=routing_events,
        turn_outcome=turn_outcome,
    )
    return {
        "skills": skills,
        "memory_snapshot": memory_snapshot,
        "session": session,
        "mode": mode,
        "interface": interface,
        "diff_mode": diff_mode,
        "memory_mode": memory_mode,
        "stint": stint,
        "default_repl": default_repl,
        "routing": routing,
        "curate_queue": curate_queue,
        "promotion_seen": promotion_seen,
        "revise_state": revise_state,
        "init_state": init_state,
        "boundary_revise": boundary_revise,
        "arm_revise": _make_arm_revise(revise_state, boundary_revise),
        "current_model": current_model,
        "session_turns": [],
        "turn_interfaces": [],
        "routing_events": routing_events,
        "turn_outcome": turn_outcome,
        "stash_path": stash_path,
        "rich": rich,
        "slot": _steering_slot_for(agent),
        "broker": broker,
        "session_cancel": session_cancel,
        "session_pump": session_pump,
        "btw_session": btw_session,
        "side_pool": ThreadPoolExecutor(max_workers=1),
    }


def _next_dispatched_turn(
    st: dict[str, Any],
    agent: Any,
    session_id: str,
    index: SessionIndex,
    next_prefill: str,
) -> tuple[str, Any, str, str]:
    """Run boundary memory review, prompt read, idle btw drain, and dispatch."""
    st["boundary_revise"]["template"] = None
    st["memory_snapshot"] = _run_boundary_memory_review(
        st["memory_snapshot"],
        st["promotion_seen"],
        st["curate_queue"],
        st["memory_mode"],
        st["arm_revise"],
    )
    kind, text = _read_turn_input(
        st["session"],
        st["broker"],
        st["btw_session"],
        st["boundary_revise"]["template"],
        initial_buf=next_prefill,
    )
    if kind != _INPUT_LINE:
        return (kind, None, "", "")
    _drain_idle_btw(
        agent,
        st["btw_session"],
        st["broker"],
        st["current_model"],
        st["session_turns"],
    )
    action, message, text = _dispatch_turn_input(
        agent,
        text,
        st["boundary_revise"]["template"],
        st["revise_state"],
        session_id,
        index,
        st["mode"],
        st["current_model"],
        st["session_turns"],
        st["skills"],
        _make_harness_skills_refresher(agent, st["skills"], st["btw_session"]),
        st["memory_mode"],
        st["curate_queue"],
        st["init_state"],
        st["routing"],
        st["routing_events"],
        st["interface"],
        st["stint"],
        diff_mode=st["diff_mode"],
    )
    _emit_skill_match_note(st["skills"], action, text)
    return (_INPUT_LINE, action, message, text)


def _next_agent_turn(
    st: dict[str, Any],
    agent: Any,
    session_id: str,
    index: SessionIndex,
    prefill: list[str],
) -> tuple[str, Any, str] | None:
    """Serve idle prompts, replies, and /model switches; return next agent turn or None on exit."""
    while True:
        kind, action, message, text = _next_dispatched_turn(
            st, agent, session_id, index, prefill[0]
        )
        prefill[0] = ""
        if kind == _INPUT_SKIP:
            continue
        if kind == _INPUT_EXIT or action == "exit":
            return None
        if action in ("prefill", "reply"):
            prefill[0] = _handle_prefill_or_reply(
                action=action,
                agent=agent,
                message=message,
                mode=st["mode"],
                text=text,
                session_id=session_id,
                index=index,
                rich=st["rich"],
                stash_path=st["stash_path"],
                btw=st["btw_session"],
                turn_outcome=st.get("turn_outcome"),
            )
            continue
        if action == "model" and message is not None:
            st["current_model"] = _handle_model_switch_action(
                agent,
                action,
                message,
                current_model=st["current_model"],
                rich=st["rich"],
                index=index,
                session_id=session_id,
                stash_path=st["stash_path"],
                routing=st["routing"],
                turn_outcome=st.get("turn_outcome"),
            )
            continue
        return (action, message, text)


def run_loop(
    agent: Any,
    *,
    session_id: str,
    index: SessionIndex,
    model_id: str | None = None,
    codeact: str | None = None,
) -> None:
    """Run the REPL until Ctrl-D or /exit."""
    st = _boot_loop_session(
        agent, session_id=session_id, index=index, model_id=model_id, codeact=codeact
    )
    default_repl = default_repl_handle(agent)
    interface = st["interface"]
    stint = st["stint"]
    cancel_armed_at: float | None = None
    titled = False
    prefill = [""]
    while (turn := _next_agent_turn(st, agent, session_id, index, prefill)) is not None:
        action, message, text = turn
        steering = SteeringState()
        turn_id = f"{session_id}:{uuid.uuid4().hex}"
        cancel_event = threading.Event()
        both_running = threading.Event()
        btw = st["btw_session"]
        reader = None
        cancelled = False
        swapped = False
        review_turn = _is_review_turn(action, message)
        note_plan = not review_turn
        prev_sigint = _install_turn_sigint_handler(cancel_event, both_running)
        try:
            with output_context():
                _bind_gate_turn(agent, turn_id)
                steering.bind_turn(turn_id)
                st["slot"].state = steering
                _set_gate_mode(agent, st["mode"].mode)
                _set_review_read_only(agent, review_turn, True)
                reader = start_steering_reader(steering, gate_open, on_btw=btw.submit)
                turn_interface = (
                    "tool"
                    if review_turn
                    else resolve_turn_interface(interface.resolve_turn())
                )
                agent_text, routing_ask = _compose_turn_inputs(
                    review_turn=review_turn,
                    message=message,
                    text=text,
                    mode=st["mode"],
                    turn_interface=turn_interface,
                )
                swapped = swap_for_code_turn(
                    agent,
                    turn_interface,
                    stint.tool if turn_interface == "code" else None,
                    default_repl,
                )
                st["current_model"], did_run = _run_routed_attachment_turn(
                    agent,
                    text=text,
                    agent_text=agent_text,
                    routing_ask=routing_ask,
                    scan_attachments=not review_turn,
                    turn_id=turn_id,
                    cancel_event=cancel_event,
                    btw_session=btw,
                    both_running=both_running,
                    side_pool=st["side_pool"],
                    current_model=st["current_model"],
                    session_turns=st["session_turns"],
                    turn_interface=turn_interface,
                    turn_interfaces=st["turn_interfaces"],
                    mode=st["mode"],
                    revise_state=st["revise_state"],
                    init_state=st["init_state"],
                    curate_queue=st["curate_queue"],
                    index=index,
                    session_id=session_id,
                    rich=st["rich"],
                    stash_path=st["stash_path"],
                    routing=st["routing"],
                    routing_events=st["routing_events"],
                    turn_outcome=st.get("turn_outcome"),
                )
                note_plan = note_plan and did_run
        except KeyboardInterrupt:
            cancelled = True
            cancel_armed_at = _handle_turn_cancel_path(
                agent,
                session_id,
                index,
                cancel_event,
                btw,
                cancel_armed_at,
                st["revise_state"],
                st["init_state"],
            )
        finally:
            _set_review_read_only(agent, review_turn, False)
            restore_after_turn(agent, swapped, default_repl)
            _restore_turn_handlers(prev_sigint, reader, st["slot"])
        titled = _finish_turn(
            st["mode"],
            cancelled,
            titled,
            agent,
            session_id,
            index,
            text,
            note_plan=note_plan,
        )
    _close_loop_session(
        agent,
        st["btw_session"],
        st["broker"],
        st["current_model"],
        st["session_turns"],
        st["side_pool"],
        st["session_pump"],
        index,
        session_id,
        stint=st["stint"],
        session_cancel=st["session_cancel"],
    )
