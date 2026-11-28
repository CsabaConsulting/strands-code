"""Leading-slash dispatch router (D-02/D-03)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

from strands_code_cli.dispatch.help import build_usage_hint, help_message
from strands_code_cli.dispatch.memory_cmd import (
    _init_action,
    _memory_message,
    _revise_action,
)
from strands_code_cli.dispatch.model_picker import (
    _model_message,
    _model_warn_action,
    _routing_warns,
)
from strands_code_cli.dispatch.route_setup import _route_message
from strands_code_cli.dispatch.session_cmd import (
    _clear_message,
    _compact_message,
    _context_message,
    _cost_message,
    _diff_message,
    _forget_message,
    _policy_message,
    _rename_message,
    _resume_message,
    _search_message,
)
from strands_code_cli.dispatch.skills_cmd import _dispatch_skill_turn, _skills_message
from strands_code_cli.policy.mode import (
    APPROVE_EMPTY,
    APPROVE_EXECUTE,
    APPROVE_OK,
    MODE_USAGE,
    ModeState,
)

if TYPE_CHECKING:
    from strands_code_cli.memory.memory_modes import (
        CurateQueue,
        InitState,
        MemoryModeState,
        ReviseState,
    )
    from strands_code_cli.memory.skills import SkillIndex
    from strands_code_cli.policy.codeact import CodeactState
    from strands_code_cli.policy.diff_gate import DiffModeState
    from strands_code_cli.routing.strategy import RoutingState
    from strands_code_cli.session.session_index import SessionIndex

USAGE_HINT = build_usage_hint()
_MODE_USAGE = MODE_USAGE


def _mode_holder(mode: ModeState | None) -> ModeState:
    """Loop-owned holder when present, else a throwaway Act default."""
    return mode if mode is not None else ModeState()


def _mode_message(rest: str, mode: ModeState | None) -> str:
    """Handle /mode: report, switch with announcement, or usage — replies only."""
    holder = _mode_holder(mode)
    verb = rest.strip().lower()
    if not verb:
        return holder.announce()
    if verb in ("plan", "act"):
        return holder.set(verb)
    return _MODE_USAGE


def _codeact_holder(codeact: CodeactState | None) -> CodeactState:
    """Loop-owned holder when present, else a throwaway tool default."""
    from strands_code_cli.policy.codeact import CodeactState

    return codeact if codeact is not None else CodeactState()


def _codeact_message(rest: str, codeact: CodeactState | None) -> str:
    """Handle /codeact: report, switch with announcement, or usage — replies only."""
    from strands_code_cli.policy.codeact import CODEACT_USAGE

    holder = _codeact_holder(codeact)
    verb = rest.strip().lower()
    if not verb:
        return holder.announce()
    if verb in ("tool", "code", "both"):
        return holder.set(verb)
    return CODEACT_USAGE


def _codeact_route_action(
    cmd: str, rest: str, codeact: CodeactState | None
) -> tuple[str, str | None]:
    """Handle /code + /tool one-shot routing: arm, then start the ask."""
    from strands_code_cli.policy.codeact import CODEACT_ROUTE_USAGE

    if not rest:
        return ("reply", CODEACT_ROUTE_USAGE)
    _codeact_holder(codeact).arm_one_shot("code" if cmd == "/code" else "tool")
    return ("agent", rest)


def _approve_message(mode: ModeState | None) -> tuple:
    """Handle /approve: explicit plan handoff gated on a pending plan."""
    if mode is None or not mode.pending_plan:
        return ("reply", APPROVE_EMPTY)
    mode.approve()
    return ("agent", f"{APPROVE_OK}\n{APPROVE_EXECUTE}")


def _review_action(rest: str, cwd: str | Path | None) -> tuple[str, Any]:
    """Handle /review pre-collection returning ('review', payload) or ('reply', msg)."""
    from strands_code_cli.dispatch.review import collect_review_turn

    payload, reply = collect_review_turn(rest, cwd=cwd)
    if payload is not None:
        return ("review", payload)
    return ("reply", reply or "Nothing to review.")


def _file_action(rest: str, cwd: str | Path | None) -> tuple[str, str | None]:
    """Handle /file picker returning prompt pre-fill or informational reply."""
    from strands_code_cli.dispatch.attachments import pick_file_for_prompt

    prefill, reply = pick_file_for_prompt(rest, cwd=cwd)
    if prefill is not None:
        return ("prefill", prefill)
    return ("reply", reply or "No workspace file selected.")


def _dispatch_session_cmds(
    cmd: str, index: SessionIndex, session_id: str, rest: str
) -> tuple[str, str | None] | None:
    """Session slash commands; None when cmd is not a session command."""
    if cmd == "/exit":
        return ("exit", None)
    if cmd == "/resume":
        return ("reply", _resume_message(index, rest))
    if cmd == "/rename":
        return ("reply", _rename_message(index, session_id, rest))
    if cmd == "/forget":
        return ("reply", _forget_message(index, session_id, rest))
    return None


def _dispatch_config_cmds(
    cmd: str,
    rest: str,
    cwd: str | Path | None,
    mode: ModeState | None,
    session_id: str,
    diff_mode: DiffModeState | None,
    agent: Any = None,
) -> tuple[str, str | None] | None:
    """Config/policy slash commands; None when cmd is not one of them."""
    if cmd == "/diff":
        return ("reply", _diff_message(session_id, rest, diff_mode=diff_mode, cwd=cwd))
    if cmd == "/search":
        return ("reply", _search_message(rest, cwd if cwd is not None else os.getcwd()))
    if cmd == "/policy":
        return ("reply", _policy_message(rest, agent=agent))
    if cmd == "/mode":
        return ("reply", _mode_message(rest, mode))
    return None


def _dispatch_memory_cmds(
    cmd: str,
    rest: str,
    cwd: str | Path | None,
    memory_mode: MemoryModeState | None,
    curate: CurateQueue | None,
    revise: ReviseState | None,
    init: InitState | None,
    skills: SkillIndex | None,
    harness_skills_refresh: Any,
    mode: ModeState | None,
) -> tuple[str, str | None] | None:
    """Memory/skills slash commands; None when cmd is not one of them."""
    if cmd == "/memory":
        if rest.partition(" ")[0].strip().lower() == "revise":
            return _revise_action(rest, revise)
        return ("reply", _memory_message(rest, memory_mode, curate))
    if cmd == "/init":
        return _init_action(rest, cwd if cwd is not None else os.getcwd(), init)
    if cmd == "/skills":
        return ("reply", _skills_message(rest, skills, harness_skills_refresh))
    if cmd == "/approve":
        return _approve_message(mode)
    return None


def _dispatch_model_cmds(
    cmd: str,
    rest: str,
    current_model: str | None,
    routing: RoutingState | None,
    session_turns: list | None,
    routing_events: list | None,
    agent,
    session_id: str,
) -> tuple[str, str | None] | None:
    """Model/cost/context slash commands; None when cmd is not one of them."""
    if cmd == "/model":
        action, selection = _model_message(rest, current_model)
        if action == "model" and selection is not None and _routing_warns(routing):
            return _model_warn_action(selection)
        return (action, selection)
    if cmd == "/cost":
        return (
            "reply",
            _cost_message(session_turns, current_model, rest, routing_events),
        )
    if cmd == "/compact":
        return ("reply", _compact_message(agent))
    if cmd == "/clear":
        return ("reply", _clear_message(agent, session_id))
    if cmd == "/context":
        return ("reply", _context_message(agent, current_model, session_turns))
    return None


def _dispatch_builtin_wins(
    cmd: str,
    rest: str,
    routing: RoutingState | None,
    interface: CodeactState | None,
    skills: SkillIndex | None = None,
    cwd: str | Path | None = None,
) -> tuple[str, str | None] | None:
    """Builtin commands placed before the skills-dynamic branch (shadow-proof)."""
    if cmd == "/btw":
        return ("agent", rest) if rest else ("reply", "Usage: /btw <side question>")
    if cmd == "/route":
        return ("reply", _route_message(rest, routing))
    if cmd == "/codeact":
        return ("reply", _codeact_message(rest, interface))
    if cmd in ("/code", "/tool"):
        return _codeact_route_action(cmd, rest, interface)
    if cmd == "/help":
        return ("reply", help_message(rest, skills))
    if cmd == "/file":
        return _file_action(rest, cwd)
    if cmd == "/review":
        return _review_action(rest, cwd)
    return None


def dispatch(
    text: str,
    *,
    session_id: str,
    index: SessionIndex,
    cwd: str | Path | None = None,
    diff_mode: DiffModeState | None = None,
    mode: ModeState | None = None,
    current_model: str | None = None,
    agent=None,
    session_turns: list | None = None,
    skills: SkillIndex | None = None,
    harness_skills_refresh: Any = None,
    memory_mode: MemoryModeState | None = None,
    curate: CurateQueue | None = None,
    revise: ReviseState | None = None,
    init: InitState | None = None,
    routing: RoutingState | None = None,
    routing_events: list | None = None,
    interface: CodeactState | None = None,
) -> tuple[str, str | None]:
    """Route one REPL line: slash commands handled, anything else is an agent turn."""
    stripped = text.strip()
    if not stripped.startswith("/"):
        from strands_code_cli.policy.codeact import CODEACT_ROUTE_USAGE

        if _codeact_holder(interface).interface == "both":
            return ("reply", CODEACT_ROUTE_USAGE)
        return ("agent", None)
    head, _, arg = stripped.partition(" ")
    cmd = head.lower()
    rest = arg.strip()
    for handled in (
        _dispatch_session_cmds(cmd, index, session_id, rest),
        _dispatch_config_cmds(cmd, rest, cwd, mode, session_id, diff_mode, agent=agent),
        _dispatch_memory_cmds(
            cmd,
            rest,
            cwd,
            memory_mode,
            curate,
            revise,
            init,
            skills,
            harness_skills_refresh,
            mode,
        ),
        _dispatch_model_cmds(
            cmd,
            rest,
            current_model,
            routing,
            session_turns,
            routing_events,
            agent,
            session_id,
        ),
        _dispatch_builtin_wins(cmd, rest, routing, interface, skills, cwd),
    ):
        if handled is not None:
            return handled
    if skills is not None:
        skill_turn = _dispatch_skill_turn(head[1:], rest, skills)
        if skill_turn is not None:
            return skill_turn
    return ("reply", f"Unknown command {head!r}. {USAGE_HINT}")
