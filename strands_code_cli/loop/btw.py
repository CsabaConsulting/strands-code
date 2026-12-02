"""Mid-turn /btw side channel: parallel side agent, fenced delivery (LOOP-03).

A ``/btw <question>`` line typed mid-turn carves out of steering (see
:mod:`strands_code_cli.loop.steering`) and spawns a side agent that runs in
parallel with the main turn: same model, same tools, same approval
gate, forked main history, recall-only shared memory. Its answer
streams live as a fenced block while main output flows outside it, and
the Q&A appends to main history at the turn boundary.

Threading contract: the steering reader thread only enqueues the
question; the main-thread pump builds and submits the side agent, so
agent construction never happens off the main thread. Both callback
handlers serialize whole message blocks on :data:`RENDER_LOCK`, so
fenced side blocks never tear against main output. Workers never open
:func:`~strands_code_cli.ui.output.output_context` — they print into the
turn's already-open proxy.
"""

from __future__ import annotations

import queue
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from rich.console import Console
from strands.models import Model
from strands_harness import create_harness
from strands_harness.memory import resolve_memory

from strands_code_agent.code_agent import CODE_AGENT_INSTRUCTIONS
from strands_code_cli.loop.subagent import build_cli_subagent
from strands_code_cli.memory.memory_file import load_memory, register_memory_plugin
from strands_code_cli.model.history import convert_media_block
from strands_code_cli.model.model_switch import (
    SUMMARY_LABEL,
    model_id_of,
    scoped_base_url,
    supports_documents,
    supports_images,
)
from strands_code_cli.model.resolve import (
    configure_base_url_for_model,
    configure_gemini_for_model,
    configure_openai_for_model,
    configure_streaming_for_model,
    reconcile_delegate_builtin_tools,
)
from strands_code_cli.policy.monty import fresh_tools_for_delegate
from strands_code_cli.policy.tool_use_guard import register_reject_caller_tool_use_hook
from strands_code_cli.ui.console import RENDER_LOCK, console, sanitize_line
from strands_code_cli.ui.output import print_plain

BTW_QUESTION_CHARS = 60
"""Question prefix length carried in the fence header (single line)."""

BTW_USAGE = "Usage: /btw <side question>"
"""Idle usage text; also the mid-turn reply for a bare ``/btw`` line."""

BTW_NOTED = "Side question noted — answering in parallel."
"""Submit echo when no side answer runs (idle-side submit)."""

BTW_QUEUED_TEMPLATE = "Side question queued (#{depth} in line) — answering in parallel."
"""Submit echo when a side answer runs (``{depth}`` is the post-put depth)."""

BTW_IDLE_APPROVAL = "btw approval needed — will prompt when the next turn starts."
"""Bounded-wait notice (D-11 fallback): a side approval waits for a turn pump."""

BTW_FRAMING = (
    "Side task: answer ONLY the trailing btw question directly and concisely, "
    "then end the turn; all earlier user turns are read-only context owned and "
    "handled by the main agent — do not perform, continue, or anticipate them. "
    "The main task continues in parallel and your answer lands as a fenced side block."
)
"""One framing line appended to the side agent's instructions."""

BTW_FORK_PREAMBLE = (
    "The conversation so far is the main agent's: read-only context owned and "
    "handled by the main agent — do not perform, continue, or anticipate it. "
    "You are its side channel answering ONLY the btw question below while the "
    "main task continues."
)
"""Frames the forked history's trailing question (mirrors the harness fork preamble)."""

BTW_INFLIGHT_MARKER = (
    "[In-flight main task — context only, owned and handled by the main agent; "
    "do not perform:]"
)
"""Scope label for the unanswered main directive in a forked side prompt."""


def _fence_title(question: str) -> str:
    """Single-line sanitized fence title: first 60 chars of the question."""
    return sanitize_line(" ".join(question.split()))[:BTW_QUESTION_CHARS]


class LockedHandler:
    """Render-lock proxy around a callback handler (behavior-preserving).

    Forwards every ``__call__`` kwarg bundle to the inner handler with
    the whole message block held under :data:`RENDER_LOCK`, so main
    output and fenced side blocks interleave only at block granularity.
    Exposes the wrapped handler as :attr:`inner`.
    """

    def __init__(self, inner: Any) -> None:
        self.inner = inner

    def __call__(self, **kwargs: Any) -> Any:
        with RENDER_LOCK:
            return self.inner(**kwargs)


class FencedBtwHandler:
    """Fenced side-block wrapper around the shared callback handler.

    Prints the ``--- btw: <question> ---`` header, delegates the
    message to the inner (shared, locked) handler, then prints the
    ``--- end btw ---`` footer — all three under :data:`RENDER_LOCK`
    so the block lands contiguously. Messages without content return
    None with no fence (no empty blocks for metadata-only events).
    """

    def __init__(self, inner: Any, question: str) -> None:
        self.inner = inner
        self.question = question
        owned = getattr(inner, "console", None)
        self.console = owned if isinstance(owned, Console) else console

    def __call__(self, **kwargs: Any) -> None:
        message = kwargs.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not content:
            return None
        with RENDER_LOCK:
            print_plain(self.console, f"--- btw: {_fence_title(self.question)} ---")
            try:
                self.inner(**kwargs)
            finally:
                print_plain(self.console, "--- end btw ---")
        return None


def render_btw_error(question: str, exc: BaseException) -> None:
    """Render a side failure as a fenced error block (never silent).

    Same fence shape as answers; the body names the exception so a
    failed side run stays visible in the transcript.
    """
    with RENDER_LOCK:
        print_plain(console, f"--- btw: {_fence_title(question)} ---")
        print_plain(
            console,
            f"btw failed ({type(exc).__name__}): {sanitize_line(exc, max_len=500)}",
        )
        print_plain(console, "--- end btw ---")


def render_btw_dropped(question: str, waiting: bool) -> None:
    """Render an exit-drop as a fenced note naming the question (G-7-1-R2 B).

    Same fence shape as answers; the body names the live question and
    its state at drop time (waiting on an approval vs still running)
    so exiting with a live side run is never silent — and never
    promises a next turn.
    """
    state = "was waiting on approval" if waiting else "was still running"
    with RENDER_LOCK:
        print_plain(console, f"--- btw: {_fence_title(question)} ---")
        print_plain(console, f"Side answer dropped on exit — {state}.")
        print_plain(console, "--- end btw ---")


def render_btw_cancelled(question: str) -> None:
    """Render a side cancel as a fenced note, never a failure (G-7-2 F-2).

    Same fence shape as answers; the body names the cancel so a
    cancelled side run reads as user intent in the transcript, not as
    an internal exception.
    """
    with RENDER_LOCK:
        print_plain(console, f"--- btw: {_fence_title(question)} ---")
        print_plain(console, "Cancelled by user")
        print_plain(console, "--- end btw ---")


def _convert_fork_summary(block: Mapping[str, Any]) -> dict[str, Any] | None:
    """Convert a SummaryBlock for a /btw side fork, or None when blank."""
    payload = block.get("summary")
    text = payload.get("text") if isinstance(payload, dict) else None
    return (
        {"text": f"{SUMMARY_LABEL}\n{text}"}
        if isinstance(text, str) and text.strip()
        else None
    )


def _convert_fork_block(
    block: Mapping[str, Any],
    answered: set[str],
    *,
    allow_media: bool = True,
    allow_images: bool | None = None,
    allow_documents: bool | None = None,
) -> dict[str, Any] | None:
    """Convert one content block for a /btw side fork, or None to drop it."""
    if "reasoningContent" in block or "injected" in block:
        return None
    if "toolUse" in block and block["toolUse"].get("toolUseId") not in answered:
        return None
    if "summary" in block:
        return _convert_fork_summary(block)
    img_ok = allow_media if allow_images is None else allow_images
    doc_ok = allow_media if allow_documents is None else allow_documents
    copied = convert_media_block(
        block, media_ok=allow_media, images_ok=img_ok, documents_ok=doc_ok
    )
    if isinstance(copied.get("toolUse"), dict):
        copied["toolUse"].pop("reasoningSignature", None)
    return copied


def _fork_message_content(
    message: Mapping[str, Any],
    answered: set[str],
    *,
    allow_media: bool = True,
    allow_images: bool | None = None,
    allow_documents: bool | None = None,
) -> list[dict[str, Any]]:
    """Filter/convert one parent message's blocks for a /btw side-agent fork."""
    blocks: list[dict[str, Any]] = []
    for block in message.get("content", []):
        converted = _convert_fork_block(
            block,
            answered,
            allow_media=allow_media,
            allow_images=allow_images,
            allow_documents=allow_documents,
        )
        if converted is not None:
            blocks.append(converted)
    return blocks


def _answered_tool_use_ids(messages: list | None) -> set[str]:
    """Return all toolUseIds that already received a toolResult."""
    answered: set[str] = set()
    for message in messages or ():
        for block in message.get("content", ()):
            result = block.get("toolResult") if isinstance(block, Mapping) else None
            if isinstance(result, Mapping) and isinstance(result.get("toolUseId"), str):
                answered.add(result["toolUseId"])
    return answered


def _append_framed_btw(forked: list[dict[str, Any]], question: str) -> None:
    """Append the framed btw question, preserving alternating role discipline."""
    framed = {"text": f"{BTW_FORK_PREAMBLE}\n\n{question}"}
    if not forked or forked[-1]["role"] != "user":
        forked.append({"role": "user", "content": [framed]})
        return
    for block in forked[-1]["content"]:
        if "text" in block and "toolResult" not in block:
            block["text"] = f"{BTW_INFLIGHT_MARKER}\n{block['text']}"
            break
    forked[-1]["content"].append(framed)


def fork_btw_history(
    messages: list | None,
    question: str,
    *,
    allow_media: bool = True,
    allow_images: bool | None = None,
    allow_documents: bool | None = None,
) -> list:
    """Fork parent history for the side agent (replicated harness "all")."""
    answered = _answered_tool_use_ids(messages)
    forked: list[dict[str, Any]] = []
    for message in messages or ():
        content = _fork_message_content(
            message,
            answered,
            allow_media=allow_media,
            allow_images=allow_images,
            allow_documents=allow_documents,
        )
        if not content:
            continue
        if forked and forked[-1]["role"] == message["role"]:
            forked[-1]["content"].extend(content)
        else:
            forked.append({"role": message["role"], "content": content})
    _append_framed_btw(forked, question)
    return forked


def append_btw_turn(messages: list, question: str, answer: str) -> None:
    """Append one completed side Q&A to main history (boundary flush).

    Main-thread only, at the main-turn boundary: the user turn carries
    the ``/btw`` escape verbatim and the assistant turn the verbatim
    side answer, so the main agent can reference the exchange.
    """
    messages.extend(
        [
            {"role": "user", "content": [{"text": f"/btw {question}"}]},
            {"role": "assistant", "content": [{"text": answer}]},
        ]
    )


def register_btw_cancel(broker: Any, btw: BtwContext) -> None:
    """Bind the side channel's cancel event under ``"btw"`` (spawn time).

    The broker rides a parameter so this module never imports the gate
    layer — the policy_gate → btw ``RENDER_LOCK`` import stays acyclic.
    """
    if broker is not None:
        broker.register_cancel("btw", btw.cancel_event)


def unregister_btw_cancel(broker: Any) -> None:
    """Drop the ``"btw"`` cancel binding (side completion)."""
    if broker is not None:
        broker.unregister_cancel("btw")


class BtwQueue:
    """Unbounded FIFO of side questions with depth-returning submit (D-10).

    Backed by :class:`queue.Queue`: no cap, no eviction, no silent
    loss — the pump spawns one side agent at a time in submit order
    and the depth echo is the attention control. Only stripped
    non-empty question strings are held; blank submits raise rather
    than enqueue a no-op side run.
    """

    def __init__(self) -> None:
        self._queue: queue.Queue[str] = queue.Queue()

    def put(self, question: str) -> int:
        """Enqueue one question; return the post-put depth (1-based).

        Raises:
            ValueError: When the question is blank after stripping.
        """
        cleaned = question.strip()
        if not cleaned:
            raise ValueError("btw question must not be blank")
        self._queue.put(cleaned)
        return self._queue.qsize()

    def get_nowait(self) -> str:
        """Next queued question (FIFO); raises ``queue.Empty`` when idle."""
        return self._queue.get_nowait()

    def empty(self) -> bool:
        """True when no question waits."""
        return self._queue.empty()

    def qsize(self) -> int:
        """Current queued depth (approximate under concurrency)."""
        return self._queue.qsize()

    @property
    def depth(self) -> int:
        """Alias for :meth:`qsize` (readable submit-site spelling)."""
        return self._queue.qsize()


@dataclass
class BtwContext:
    """Session side-channel state (loop-owned, main-thread driven).

    The reader thread only submits questions into :attr:`spawn_queue`
    via :meth:`submit` (never spawns inline); the pump builds,
    submits, and reaps side agents. Completed turns wait in
    :attr:`pending` as ``(question, answer, result, reported_cost)``
    tuples for the boundary flush; :attr:`done` flips once a side
    answer lands.
    :attr:`running` mirrors the side worker's lifetime for the submit
    echo (set while a side agent runs, cleared once drained).
    :attr:`cancel_targets` records the chooser answer (D-08) when a
    turn unwinds through the cancel path, so the loop can run the
    two-press machine per named target (reset at each pump entry).

    Outliving-main (D-11): the context is session-scoped — the queue,
    pending, and running flag survive turn boundaries, and a side run
    still going when its main turn ends stays attached via
    :meth:`attach_live` for the idle drain and the next turn's pump.
    :attr:`cancel_event` is refreshed at each spawn, so it always
    names the live run's event (or a stale unobserved one when idle).
    """

    spawn_queue: BtwQueue
    build: Callable[[str], tuple[Any, list]]
    cancel_event: threading.Event
    pending: list = field(default_factory=list)
    done: bool = False
    cancel_targets: tuple = ()
    running: threading.Event = field(default_factory=threading.Event)
    live_agent: Any = None
    live_future: Any = None
    live_question: str | None = None
    approval_announced: bool = False
    discard_futures: set[int] = field(default_factory=set)

    def drain_spawn_queue(self) -> None:
        """Discard queued side questions (e.g., on /clear)."""
        while True:
            try:
                self.spawn_queue.get_nowait()
            except queue.Empty:
                return

    @property
    def has_live(self) -> bool:
        """True when a side run is attached (running or done-unreaped)."""
        return self.live_future is not None

    def attach_live(self, agent: Any, future: Any, question: str) -> None:
        """Attach a side run that outlives the pump (main-thread only)."""
        self.live_agent = agent
        self.live_future = future
        self.live_question = question

    def detach_live(self) -> tuple[Any, Any, str] | None:
        """Detach and return the live run, or None when nothing attaches."""
        if self.live_future is None:
            return None
        detached = (self.live_agent, self.live_future, self.live_question or "")
        self.live_agent = None
        self.live_future = None
        self.live_question = None
        return detached

    def take_done_live(self) -> tuple[Any, Any, str] | None:
        """Detach the live run when completed; None when none/none-done.

        Idle-drain entry: a taken run leaves :attr:`running` set while
        backlog waits (the next pump spawns into it) and clears it
        only when the queue is also empty — the same rule as the
        pump's spawn branch, so submit echoes stay truthful.
        """
        future = self.live_future
        if future is None or not future.done():
            return None
        taken = self.detach_live()
        assert taken is not None  # guarded by the live_future check above
        if self.spawn_queue.empty():
            self.running.clear()
        return taken

    def submit(self, question: str) -> int:
        """Enqueue one side question with its visible echo (D-10).

        Reader-thread entry: enqueues, then prints the ``> /btw``
        receipt plus the noted/queued status line — both under
        :data:`RENDER_LOCK` so the echo lands atomically against
        streaming output. A submit while a side answer runs reports
        its queue depth; an idle-side submit reports noted.

        Returns:
            The post-put queue depth (1-based).
        """
        depth = self.spawn_queue.put(question)
        cleaned = question.strip()
        with RENDER_LOCK:
            print_plain(console, f"> /btw {sanitize_line(cleaned)}")
            if self.running.is_set():
                print_plain(console, BTW_QUEUED_TEMPLATE.format(depth=depth))
            else:
                print_plain(console, BTW_NOTED)
        return depth


def _register_btw_gate(agent: Any, interventions: Any, *, parent: Any = None) -> None:
    """Register the /btw side agent on PolicyGateHandler and inherit read-only."""
    for handler in interventions or ():
        register = getattr(handler, "register_agent", None)
        if callable(register):
            register(agent, "btw")
            agent._policy_gate = handler
            if parent is not None:
                is_ro = getattr(handler, "is_read_only", None)
                enter_ro = getattr(handler, "enter_read_only", None)
                if callable(is_ro) and callable(enter_ro) and is_ro(parent):
                    enter_ro(agent)
            return


def _strip_steering_hook(kwargs: dict[str, Any]) -> None:
    """Drop the steering hook marker and remove that hook object by identity."""
    steering_hook = kwargs.pop("steering_hook", None)
    if "hooks" in kwargs:
        hooks = list(kwargs["hooks"] or [])
        if steering_hook is not None:
            hooks = [hook for hook in hooks if hook is not steering_hook]
        kwargs["hooks"] = hooks


def _resolve_btw_memory(parent_memory: Any) -> Any:
    """Share parent memory stores read-only, or False when parent memory is off."""
    if parent_memory is None or parent_memory is False:
        return False
    if isinstance(parent_memory, Mapping):
        return resolve_memory(
            stores=parent_memory.get("stores"),
            memory_dir=parent_memory.get("dir"),
            writable=False,
        )
    return resolve_memory(writable=False)


def _prepare_btw_model(kwargs: dict[str, Any]) -> None:
    """Clone cost-capturing wrappers and suppress harness caching on Model instances."""
    if "model" not in kwargs:
        return
    from strands_code_cli.cost.reported_cost import fresh_side_model

    # Never share the parent's cost side-channel (D-09): a replayed
    # wrapper gets its own emptied list; anything else passes through.
    kwargs["model"] = fresh_side_model(kwargs["model"])
    if isinstance(kwargs["model"], Model) or isinstance(
        getattr(kwargs["model"], "_strands_model_ref", None), str
    ):
        kwargs["caching"] = False
        kwargs.pop("effort", None)


def _rebind_btw_tools(
    kwargs: dict[str, Any],
    btw_holder: dict[str, Any],
    subagent_parent_config: Mapping[str, Any],
) -> None:
    """Isolate REPL tools and rebind ``subagent`` against the side agent holder."""
    if "tools" not in kwargs:
        return
    delegated_tools = fresh_tools_for_delegate(kwargs["tools"])
    if not isinstance(delegated_tools, (list, tuple)) or not any(
        getattr(tool_obj, "tool_name", None) == "subagent"
        for tool_obj in delegated_tools
    ):
        kwargs["tools"] = delegated_tools
        return
    kwargs["tools"] = [
        build_cli_subagent(btw_holder, subagent_parent_config)
        if getattr(tool_obj, "tool_name", None) == "subagent"
        else tool_obj
        for tool_obj in delegated_tools
    ]


def _btw_target_id(raw_model: Any, resolved_model: Any) -> str:
    """Resolve the side target model id from raw kwargs or the built agent's model."""
    if isinstance(raw_model, str) and raw_model:
        return raw_model
    return model_id_of(resolved_model, "") or model_id_of(raw_model, "")


def _configure_btw_agent(
    agent: Any,
    kwargs: Mapping[str, Any],
    *,
    parent_agent: Any,
    base_url: str | None,
    base_url_provider: str | None,
    api_mode: str | None,
) -> None:
    """Attach gate, endpoint metadata, provider hooks, and read-only memory."""
    _register_btw_gate(agent, kwargs.get("interventions"), parent=parent_agent)
    for attr, val in (
        ("_base_url", base_url),
        ("_base_url_provider", base_url_provider),
        ("_api_mode", api_mode),
    ):
        if val is not None:
            try:
                setattr(agent, attr, val)
            except (AttributeError, TypeError):
                pass
    resolved_model = getattr(agent, "model", None)
    target_id = _btw_target_id(kwargs.get("model"), resolved_model)
    configure_streaming_for_model(target_id, resolved_model)
    configure_gemini_for_model(target_id, resolved_model)
    configure_openai_for_model(target_id, resolved_model)
    configure_base_url_for_model(
        target_id,
        resolved_model,
        base_url=scoped_base_url(base_url, base_url_provider, target_id),
    )
    repl_tools = [
        t
        for t in (kwargs.get("tools") or ())
        if getattr(t, "tool_name", None) in ("python_repl", "subagent")
    ]
    if repl_tools:
        try:
            agent._delegate_repl_tools = repl_tools
        except (AttributeError, TypeError):
            pass
    register_memory_plugin(agent, load_memory)
    register_reject_caller_tool_use_hook(agent)


def build_btw_agent(
    parent_kwargs: dict[str, Any], history: list, question: str
) -> tuple[Any, list]:
    """Build the side agent via a ``create_harness`` factory rebuild.

    Replays the parent's ``create_harness`` kwargs with the delegate
    overrides: fresh cost-channel model copy, isolated ``python_repl`` via
    :func:`fresh_tools_for_delegate`, reconciled ``builtin_tools``,
    ``session`` forced off, recall-only shared memory, parent hooks minus
    ``steering_hook``, instructions plus one btw framing line, and the shared
    callback handler wrapped in :class:`FencedBtwHandler`.

    Args:
        parent_kwargs: The parent's ``create_harness`` keyword
            arguments (never mutated); may carry ``hooks`` plus a
            ``steering_hook`` marker naming the hook object to drop.
        history: Parent ``agent.messages`` snapshot to fork (D-13).
        question: The btw question tail (verbatim, unstripped framing).

    Returns:
        ``(agent, prompt)`` where ``prompt`` is the forked history
        with the framed question as its trailing user turn — the
        side invocation prompt, passed as the agent's message list.
    """
    kwargs = dict(parent_kwargs)
    base_url = kwargs.pop("_base_url", None)
    base_url_provider = kwargs.pop("_base_url_provider", None)
    api_mode = kwargs.pop("_api_mode", None)
    parent_agent = kwargs.pop("_parent_agent", None)
    _prepare_btw_model(kwargs)
    _strip_steering_hook(kwargs)
    if "builtin_tools" in kwargs:
        kwargs["builtin_tools"] = reconcile_delegate_builtin_tools(
            kwargs["builtin_tools"],
            kwargs.get("model"),
            base_url=base_url,
            base_url_provider=base_url_provider,
            api_mode=api_mode,
        )
    kwargs["session"] = False
    kwargs["memory"] = _resolve_btw_memory(kwargs.get("memory"))
    subagent_parent_config = dict(kwargs)
    for key, val in (
        ("_base_url", base_url),
        ("_base_url_provider", base_url_provider),
        ("_api_mode", api_mode),
    ):
        if val is not None:
            subagent_parent_config[key] = val
    btw_holder: dict[str, Any] = {"agent": None}
    _rebind_btw_tools(kwargs, btw_holder, subagent_parent_config)
    kwargs["instructions"] = f"{CODE_AGENT_INSTRUCTIONS}\n{BTW_FRAMING}"
    kwargs["callback_handler"] = FencedBtwHandler(kwargs["callback_handler"], question)
    agent = create_harness(**kwargs)
    btw_holder["agent"] = agent
    _configure_btw_agent(
        agent,
        kwargs,
        parent_agent=parent_agent,
        base_url=base_url,
        base_url_provider=base_url_provider,
        api_mode=api_mode,
    )
    target_id = _btw_target_id(kwargs.get("model"), getattr(agent, "model", None))
    allow_images = supports_images(target_id) if target_id else True
    allow_documents = supports_documents(target_id) if target_id else True
    prompt = fork_btw_history(
        history,
        question,
        allow_images=allow_images,
        allow_documents=allow_documents,
    )
    return agent, prompt
