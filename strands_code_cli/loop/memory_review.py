"""Turn-boundary memory curate review, /memory revise rounds, and /init drafts."""

from __future__ import annotations

import re
import sys
import threading
from collections.abc import Callable
from typing import Any

from strands_code_cli.dispatch.memory_cmd import (
    apply_memory_section,
    read_memory_section,
)
from strands_code_cli.loop.metrics import record_turn_metrics
from strands_code_cli.loop.pump import _result_text
from strands_code_cli.memory.memory_file import (
    MEMORY_RELOAD_NOTE,
    MemorySnapshot,
    load_memory,
    sweep_memory_files,
)
from strands_code_cli.memory.memory_modes import (
    CurateQueue,
    InitState,
    MemoryModeState,
    ReviseState,
    format_revise_prompt,
    silent_note,
)
from strands_code_cli.policy.codeact import codeact_label
from strands_code_cli.policy.mode import PLAN_PREFIX, ModeState
from strands_code_cli.policy.policy_gate import TurnCancelled, worker_cancelled
from strands_code_cli.ui.console import console, sanitize_display, sanitize_line
from strands_code_cli.ui.output import output_context, print_plain, prompt_inline

_FENCE_RE = re.compile(r"```[^\n]*\n(.*?)```", re.DOTALL)
"""First-fence matcher for revise/init consumer turns."""

_INIT_FENCE_RE = re.compile(
    r"```proposed:(?P<label>[^\n]*)\n(?P<body>.*?)```", re.DOTALL
)
"""Labeled-draft matcher for init consumer turns."""


def _review_answer() -> str:
    """One approve/deny/revise answer; anything unclear fails closed to deny."""
    if sys.stdin.isatty():
        from strands_code_cli.ui.choice import radio_choice

        try:
            picked = radio_choice(
                "Memory proposal",
                [
                    ("approve", "Approve — apply to memory"),
                    ("deny", "Deny — skip, don't ask again"),
                    ("revise", "Revise in words — describe the change"),
                ],
                default=1,  # fail-closed highlight on deny
            )
        except RuntimeError:
            return "deny"
        return picked if picked in ("approve", "deny", "revise") else "deny"
    # Same stream discipline as the gate: print the prompt, then bare
    # input() so echo stays on the prompt line.
    prompt_inline(console, "approve / deny / revise [deny]: ")
    typed = input().strip().lower()
    if typed in ("approve", "a", "y", "yes"):
        return "approve"
    if typed in ("revise", "r"):
        return "revise"
    return "deny"  # empty and unknown fail closed


def _review_silent(queue: CurateQueue, pending: list[Any], apply_fn: Any) -> list[str]:
    """Auto-apply promoted proposals in silent mode; keep init-* pending."""
    lines: list[str] = []
    for proposal in pending:
        if proposal.source != "promoted":
            continue
        queue.approve(proposal.id, apply_fn)
        lines.append(silent_note(proposal.section, proposal.source))
    return lines


def _prompt_one_proposal(proposal: Any) -> tuple[str, str] | None:
    """Render one pending proposal and prompt for approve/deny/revise (None on EOF/SIGINT)."""
    try:
        with output_context():
            for body_line in proposal.body.splitlines() or [""]:
                print_plain(console, f"> {sanitize_line(body_line, max_len=1000)}")
            print_plain(
                console,
                f"Source: {sanitize_display(proposal.source)} → section {sanitize_display(proposal.section)}",
            )
            answer = _review_answer()
            instruction = ""
            if answer == "revise":
                prompt_inline(console, "Describe the change in words: ")
                instruction = input().strip()
            return (answer, instruction)
    except (KeyboardInterrupt, EOFError):
        return None


def _handle_review_decision(
    queue: CurateQueue,
    proposal: Any,
    answer: str,
    instruction: str,
    apply_fn: Any,
    on_revise: Any,
) -> tuple[str | None, bool]:
    """Execute one curate review decision; return ``(transcript_line, stop_loop)``."""
    if answer == "approve":
        return queue.approve(proposal.id, apply_fn), False
    if answer == "revise":
        if not instruction.strip():
            return (
                f"Empty revise instruction — {sanitize_display(proposal.id)} kept pending.",
                False,
            )
        note = (
            on_revise(proposal, instruction)
            if on_revise is not None
            else f"Revise for {sanitize_display(proposal.id)} noted — proposal kept pending."
        )
        return note, on_revise is not None
    return queue.deny(proposal.id), False


def review_memory_queue(
    queue: CurateQueue,
    mode_state: MemoryModeState,
    apply_fn: Any,
    on_revise: Any = None,
) -> list[str]:
    """Turn-boundary curate review; returns transcript lines to print."""
    pending = queue.list_pending()
    if mode_state.mode == "silent":
        return _review_silent(queue, pending, apply_fn)
    lines: list[str] = []
    for proposal in pending:
        decision = _prompt_one_proposal(proposal)
        if decision is None:
            break
        answer, instruction = decision
        note, stop = _handle_review_decision(
            queue, proposal, answer, instruction, apply_fn, on_revise
        )
        if note:
            lines.append(note)
        if stop:
            break  # one revise turn per boundary; rest stay pending
    return lines


def _first_fence(text: str) -> tuple[str | None, str]:
    """First fenced block plus the one-line tail summary after it."""
    match = _FENCE_RE.search(text)
    if match is None:
        return None, ""
    block = match.group(1)
    if block.endswith("\n"):
        block = block[:-1]
    summary = ""
    for line in text[match.end() :].splitlines():
        if line.strip():
            summary = line.strip()
            break
    return block, summary


def _revise_answer() -> str:
    """One accept/revert/iterate answer; anything unclear fails closed to revert."""
    if sys.stdin.isatty():
        from strands_code_cli.ui.choice import radio_choice

        try:
            picked = radio_choice(
                "Memory revision",
                [
                    ("accept", "Accept — apply the revision"),
                    ("revert", "Revert — keep the previous text"),
                    ("iterate", "Iterate — describe another change"),
                ],
                default=1,  # fail-closed highlight on revert
            )
        except RuntimeError:
            return "revert"
        return picked if picked in ("accept", "revert", "iterate") else "revert"
    prompt_inline(console, "accept / revert / iterate [revert]: ")
    typed = input().strip().lower()
    if typed in ("accept", "a", "y", "yes"):
        return "accept"
    if typed in ("iterate", "i"):
        return "iterate"
    return "revert"  # empty and unknown fail closed


def _prompt_revise_choice(block: str, summary: str) -> tuple[str, str]:
    """Display the proposed fence/summary and prompt accept/revert/iterate."""
    with output_context():
        for line in block.splitlines() or [""]:
            print_plain(console, f"> {sanitize_line(line, max_len=1000)}")
        if summary:
            print_plain(console, f"Summary: {sanitize_display(summary, max_len=1000)}")
        answer = _revise_answer()
        instruction = ""
        if answer == "iterate":
            prompt_inline(console, "Describe the change in words: ")
            instruction = input().strip()
        return answer, instruction


def _apply_accepted_revision(
    section: str,
    block: str,
    revise_state: ReviseState,
    apply_fn: Any,
    curate_queue: CurateQueue | None,
) -> str:
    """Apply an accepted revise block, resolve any source proposal, and disarm."""
    apply_fn(section, block)
    if curate_queue is not None and revise_state.proposal_id:
        curate_queue.resolve_revised(revise_state.proposal_id)
    revise_state.disarm()
    return f"Memory section '{sanitize_display(section)}' updated."


def consume_revise_turn(
    result_text: str,
    revise_state: ReviseState,
    apply_fn: Any,
    *,
    curate_queue: CurateQueue | None = None,
) -> str | None:
    """Consume one armed revise round; None means iterate (still armed)."""
    section = revise_state.section
    safe_section = sanitize_display(section)
    block, summary = _first_fence(result_text)
    if block is None:
        revise_state.disarm()
        return (
            f"No fenced block found — revision discarded, '{safe_section}' unchanged."
        )
    try:
        answer, instruction = _prompt_revise_choice(block, summary)
    except KeyboardInterrupt:
        revise_state.disarm()
        raise
    except EOFError:
        revise_state.disarm()
        return f"Reverted — '{safe_section}' unchanged."
    if answer == "accept":
        return _apply_accepted_revision(
            section, block, revise_state, apply_fn, curate_queue
        )
    if answer == "iterate" and instruction:
        revise_state.arm(
            section,
            revise_state.previous_text,
            instruction,
            proposal_id=revise_state.proposal_id,
        )
        return None
    revise_state.disarm()
    return f"Reverted — '{safe_section}' unchanged."


def _direct_invoke(agent: Any, follow_up: str, cancel_event: threading.Event) -> Any:
    """Fallback single-agent invoke when no pump hook is passed."""
    if hasattr(agent, "cancel_signal"):
        return agent(follow_up, cancel_signal=cancel_event)
    return agent(follow_up)


def _run_revise_followup(
    agent: Any,
    revise_state: ReviseState,
    cancel_event: threading.Event,
    session_turns: list,
    current_model: str,
    mode: ModeState,
    turn_interface: str,
    turn_interfaces: list | None,
    invoke_fn: Any,
) -> Any | None:
    """Run one revise follow-up round; returns follow-up result or None on failure."""
    follow_up = format_revise_prompt(
        revise_state.section,
        revise_state.previous_text,
        revise_state.instruction,
    )
    if mode.mode == "plan":
        follow_up = f"{PLAN_PREFIX}\n\n{follow_up}"
    caller = invoke_fn if invoke_fn is not None else _direct_invoke
    try:
        follow_result = caller(agent, follow_up, cancel_event)
    except (KeyboardInterrupt, TurnCancelled):
        raise
    except Exception as exc:
        if worker_cancelled(exc):
            raise KeyboardInterrupt from None
        print_plain(console, f"Turn failed ({type(exc).__name__}): {exc}", style="red")
        print_plain(console, "Revise round dropped — the turn failed.")
        revise_state.disarm()
        return None
    usage = record_turn_metrics(
        follow_result,
        current_model,
        session_turns,
        model=getattr(agent, "model", None),
    )
    if turn_interfaces is not None:
        turn_interfaces.append(turn_interface)
    if usage is not None:
        print_plain(console, usage, style="dim")
    print_plain(console, codeact_label(turn_interface), style="dim")
    return follow_result


def _drain_revise_rounds(
    agent: Any,
    result: Any,
    revise_state: ReviseState,
    cancel_event: threading.Event,
    session_turns: list,
    current_model: str,
    mode: ModeState,
    apply_fn: Any = None,
    turn_interface: str = "tool",
    turn_interfaces: list | None = None,
    invoke_fn: Any = None,
    curate_queue: CurateQueue | None = None,
) -> None:
    """Consume armed revise rounds, re-invoking while the user iterates."""
    writer = apply_fn if apply_fn is not None else apply_memory_section
    text = _result_text(agent, result)
    while revise_state.armed:
        reply = consume_revise_turn(
            text, revise_state, writer, curate_queue=curate_queue
        )
        if reply is not None:
            print_plain(console, reply)
        if not revise_state.armed:
            break
        follow_result = _run_revise_followup(
            agent,
            revise_state,
            cancel_event,
            session_turns,
            current_model,
            mode,
            turn_interface,
            turn_interfaces,
            invoke_fn,
        )
        if follow_result is None:
            break
        text = _result_text(agent, follow_result)


def consume_init_turn(
    result_text: str,
    init_state: InitState,
    queue: CurateQueue,
) -> str:
    """Queue one labeled fenced block per stale section; always disarms."""
    depth = init_state.depth
    stale = set(init_state.stale_sections)
    queued_sections: set[str] = set()
    count = 0
    for match in _INIT_FENCE_RE.finditer(result_text):
        label = match.group("label").strip()
        if label not in stale or label in queued_sections:
            continue
        body = match.group("body")
        if body.endswith("\n"):
            body = body[:-1]
        queued_sections.add(label)
        if queue.propose(label, f"init-{depth}", body) is not None:
            count += 1
    init_state.disarm()
    return f"Drafted {count} sections from {depth} scan — review with /memory."


def _reload_changed_memory(memory_snapshot: MemorySnapshot) -> MemorySnapshot:
    """Reload changed memory files with one transcript note each."""
    changed = sweep_memory_files(memory_snapshot)
    if changed:
        try:
            memory_snapshot = load_memory()
        except ValueError as exc:
            print_plain(console, f"Memory reload skipped: {sanitize_display(exc)}")
            return memory_snapshot
        for changed_path in changed:
            print_plain(console, MEMORY_RELOAD_NOTE.format(filename=changed_path))
    return memory_snapshot


def _print_review_lines(review_lines: list[str]) -> None:
    """Print one turn-boundary curate review transcript line each."""
    for review_line in review_lines:
        print_plain(console, review_line)


def _boundary_revise_seed(proposal: Any) -> str:
    """Build seed text from existing MEMORY.md section and/or proposal body."""
    try:
        existing = (read_memory_section(proposal.section) or "").strip()
    except ValueError:
        existing = ""
    draft = (getattr(proposal, "body", "") or "").strip()
    if not existing:
        return draft
    if not draft:
        return existing
    source = sanitize_display(getattr(proposal, "source", "proposal") or "proposal")
    return f"{existing}\n\n[Proposed draft ({source})]:\n{draft}"


def _make_arm_revise(
    revise_state: ReviseState, boundary_revise: dict[str, Any]
) -> Callable[[Any, str], str]:
    """Build callback arming one boundary revise round from a curate proposal."""

    def _arm_revise_from_review(proposal: Any, instruction: str) -> str:
        cleaned = instruction.strip()
        pid = str(getattr(proposal, "id", "") or "")
        if not cleaned:
            return f"Empty revise instruction — {sanitize_display(pid)} kept pending."
        seed = _boundary_revise_seed(proposal)
        revise_state.arm(proposal.section, seed, cleaned, proposal_id=pid)
        boundary_revise["template"] = format_revise_prompt(
            proposal.section, seed, cleaned
        )
        return f"Revise armed for '{proposal.section}' — running."

    return _arm_revise_from_review
