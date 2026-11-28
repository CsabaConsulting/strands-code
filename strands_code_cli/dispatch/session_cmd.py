"""Session lifecycle, diff, policy, cost, context & compact slash handlers."""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
from pathlib import Path
from typing import Any

import typer

from strands_code_cli.dispatch.help import build_usage_hint
from strands_code_cli.policy.diff_gate import (
    DIFF_MODES,
    DIFF_USAGE,
    DiffModeState,
    apply_stashed,
    bounded_diff,
    store_for,
    unified_diff,
)
from strands_code_cli.session.session_index import (
    SessionIndex,
    resolve_session_prefix,
    rich_stash_path,
)
from strands_code_cli.ui.console import console, sanitize_display, sanitize_multiline
from strands_code_cli.ui.output import print_plain

_PICKER_LIMIT = 10
_FORGET_USAGE = "Usage: /forget <session-id-or-prefix>"
_SESSION_DELETE = "delete-a-session"
_SESSION_DELETE_CONFIRM = "delete-session-confirmed"
_COST_USAGE = "Usage: /cost [refresh|table [filter]]"
_SEARCH_USAGE = "Usage: /search <pattern> [--glob <glob>] [--limit <n>]"
_POLICY_USAGE = "Usage: /policy [show|last]"
_DIFF_USAGE = DIFF_USAGE
_USAGE_HINT = build_usage_hint()


def _cost_message(
    session_turns: list | None,
    current_model: str | None,
    rest: str = "",
    routing_events: list | None = None,
) -> str:
    """Run /cost: session report, live-price refresh, or table listing."""
    from strands_code_cli.cost.cost_context import (
        cost_report,
        price_table,
        refresh_report,
    )
    from strands_code_cli.cost.live_pricing import refresh_caches

    head, _, arg = rest.partition(" ")
    word = head.strip().lower()
    if not word:
        return cost_report(
            list(session_turns or []),
            current_model or "unknown-model",
            routing=routing_events,
        )
    if word == "refresh":
        return refresh_report(refresh_caches())
    if word == "table":
        return price_table(arg.strip() or None)
    return _COST_USAGE


def _compact_message(agent) -> str:
    """Run /compact: summarize-old + keep-recent, pair-atomic, then report."""
    if agent is None:
        return "No active session."
    from strands_code_cli.cost.cost_context import compact_messages, model_summarize

    before = len(getattr(agent, "messages", []) or [])
    if not before:
        return "Nothing to compact — history is empty."
    kept = compact_messages(agent, summarize=lambda old: model_summarize(agent, old))
    return f"Context compacted — {kept} recent messages kept, last ask re-grounded."


def _clear_message(agent, session_id: str) -> str:
    """Run /clear: wipe history in place, keep the session id."""
    if agent is None:
        return "No active session."
    from strands_code_cli.cost.cost_context import clear_messages

    clear_messages(agent)
    return f"Context cleared — session {session_id} kept."


def _context_message(
    agent, current_model: str | None, session_turns: list | None
) -> str:
    """Render /context: the exact item-3 field list, read-only."""
    if agent is None:
        return "No active session."
    import strands_code_cli.model.model_capabilities as model_capabilities
    from strands_code_cli.cost.cost_context import context_report

    return context_report(
        agent,
        current_model or "unknown-model",
        session_turns,
        override_count=len(model_capabilities.active_overrides()),
    )


def _diff_holder(diff_mode: DiffModeState | None) -> DiffModeState:
    return diff_mode if diff_mode is not None else DiffModeState()


def _resolve_pending_key(
    pending: dict[str, dict[str, Any]], target: str, cwd: str | Path | None
) -> str:
    """Resolve exact or cwd-relative path against ``pending`` store keys."""
    if target in pending or not target:
        return target
    base = Path(cwd) if cwd is not None else Path.cwd()
    cand = Path(target)
    if not cand.is_absolute():
        abs_cand = str(Path(os.path.normpath(base / cand)))
        if abs_cand in pending:
            return abs_cand
        try:
            res_cand = str((base / cand).resolve())
            if res_cand in pending:
                return res_cand
        except OSError:
            pass
    return target


def _render_single_diff(pending: dict[str, dict[str, Any]], target: str) -> str:
    entry = pending.get(target)
    safe_target = sanitize_display(target)
    if entry is None:
        return f"No pending change to {safe_target}."
    diff = unified_diff(
        entry.get("old_text") or "", entry.get("new_text") or "", target
    )
    preview = bounded_diff(diff, max_lines=40)
    return (
        sanitize_multiline(preview)
        if preview
        else f"No textual diff for {safe_target}."
    )


def _render_diff_show(pending: dict[str, dict[str, Any]], target: str) -> str:
    """Render bounded sanitized unified_diff previews for /diff show [path]."""
    if not pending:
        return "No pending changes."
    if target:
        return _render_single_diff(pending, target)
    blocks: list[str] = []
    for path in sorted(pending):
        entry = pending[path]
        diff = unified_diff(
            entry.get("old_text") or "", entry.get("new_text") or "", path
        )
        preview = bounded_diff(diff, max_lines=40)
        safe_op = sanitize_display(entry.get("op", "edit"))
        blocks.append(
            sanitize_multiline(preview)
            if preview
            else f"{safe_op}: {sanitize_display(path)} (no diff)"
        )
    return "\n".join(blocks)


def _diff_status_reply(
    holder: DiffModeState, pending: dict[str, dict[str, Any]]
) -> str:
    lines = [f"Diff mode: {holder.mode} ({len(pending)} pending)."]
    for path in sorted(pending):
        safe_op = sanitize_display(pending[path].get("op", "edit"))
        lines.append(f"  {safe_op}: {sanitize_display(path)}")
    return "\n".join(lines)


def _diff_discard_reply(
    store: Any, pending: dict[str, dict[str, Any]], arg: str, cwd: str | Path | None
) -> str:
    if store is None:
        return "No pending-change store for this session."
    raw_target = arg.strip()
    if raw_target:
        resolved = _resolve_pending_key(pending, raw_target, cwd)
        entry = store.pop(resolved)
        safe_target = sanitize_display(resolved)
        return (
            f"Discarded pending change to {safe_target}."
            if entry
            else f"No pending change to {safe_target}."
        )
    count = len(pending)
    store.clear()
    return f"Discarded {count} pending change(s)."


def _diff_message(
    session_id: str,
    rest: str,
    diff_mode: DiffModeState | None = None,
    cwd: str | Path | None = None,
) -> str:
    """Handle /diff: status, diff preview, session-sticky mode switch, apply/discard."""
    holder = _diff_holder(diff_mode)
    store = store_for(session_id)
    pending = store.list() if store is not None else {}
    if not rest:
        return _diff_status_reply(holder, pending)
    verb, _, arg = rest.partition(" ")
    verb = verb.lower()
    if verb == "show":
        raw_target = arg.strip()
        resolved = _resolve_pending_key(pending, raw_target, cwd) if raw_target else ""
        return _render_diff_show(pending, resolved)
    if verb in DIFF_MODES:
        return holder.set(verb)
    if verb == "apply":
        if store is None:
            return "No pending-change store for this session."
        raw_target = arg.strip()
        target = _resolve_pending_key(pending, raw_target, cwd) if raw_target else None
        return asyncio.run(apply_stashed(store, target, cwd=cwd))
    if verb == "discard":
        return _diff_discard_reply(store, pending, arg, cwd)
    return f"Unknown /diff mode {sanitize_display(verb)!r}. {_DIFF_USAGE}"


def _policy_show_reply() -> str:
    from strands_code_cli.platform_io import is_in_strands_box
    from strands_code_cli.policy.core import PolicyConfig

    try:
        config = PolicyConfig.load()
    except ValueError as exc:
        return f"Policy config error: {exc}"
    lines = [
        "Effective policy (deny-wins across home + repo union):",
        "Builtins: allow read, search, web_fetch, web_search, skills, subagent; "
        "allow GET-shaped fetch, git fetch (sensitive paths prompt).",
    ]
    lines.extend(f"  allow {rule.describe()}" for rule in config.allow)
    lines.extend(f"  deny {rule.describe()}" for rule in config.deny)
    if config.options.trust_delegated:
        lines.append("  options: trust_delegated = true")
    if is_in_strands_box():
        lines.append("Sandbox: Strands Box active (STRANDS_BOX=1)")
    return "\n".join(lines)


def _policy_message(rest: str, *, agent: Any = None) -> str:
    """Handle /policy: inspect-only replies (show rules, last covered)."""
    from strands_code_cli.policy.policy_gate import gate_for

    verb = rest.strip().lower()
    if verb in ("", "show"):
        return _policy_show_reply()
    if verb == "last":
        gate = gate_for(agent)
        covered = gate.last_covered() if gate is not None else []
        if not covered:
            return "No gated actions this session yet."
        return "Covered actions:\n" + "\n".join(f"  {line}" for line in covered)
    return f"Unknown /policy mode {verb!r}. {_POLICY_USAGE}"


def _parse_search_args(rest: str) -> tuple[str, str | None, int]:
    """Split ``/search <pattern> [--glob <glob>] [--limit <n>]`` args."""
    tokens = rest.split()
    pattern_parts: list[str] = []
    file_glob: str | None = None
    limit = 50
    pos = 0
    while pos < len(tokens):
        token = tokens[pos]
        if token == "--glob" and pos + 1 < len(tokens):
            file_glob = tokens[pos + 1]
            pos += 2
        elif token == "--limit" and pos + 1 < len(tokens):
            try:
                limit = max(1, int(tokens[pos + 1]))
            except ValueError:
                pass
            pos += 2
        else:
            pattern_parts.append(token)
            pos += 1
    return (" ".join(pattern_parts), file_glob, limit)


def _search_message(rest: str, cwd: str | Path) -> str:
    """Run the search tool synchronously; never triggers a model turn."""
    from strands_code_agent.search_tool import format_hits, run_search

    pattern, file_glob, limit = _parse_search_args(rest)
    if not pattern:
        return _SEARCH_USAGE
    try:
        output = run_search(pattern, file_glob=file_glob, limit=limit, cwd=cwd)
    except ValueError as exc:
        return f"Cannot search: {exc}"
    return format_hits(pattern, output)


def _resume_message(index: SessionIndex, rest: str) -> str:
    """Render /resume output: one session hint (exact or unique prefix), or recent list."""
    if rest:
        entries = {e["id"]: e for e in index.list_recent(limit=None)}
        resolved, err, _ = resolve_session_prefix(set(entries), rest)
        if err is not None:
            return err
        if resolved is not None:
            entry = entries[resolved]
            title = entry.get("title", "untitled")
            return f"To resume '{title}', exit and relaunch with --session-id {entry['id']}."
        return f"Unknown session id {rest!r}. {_USAGE_HINT}"
    entries = index.list_recent(limit=_PICKER_LIMIT)
    if not entries:
        return "No previous sessions yet."
    lines = ["Recent sessions:"]
    for entry in entries:
        lines.append(f"  {entry['id'][:8]}  {entry.get('title', 'untitled')}")
    lines.append("Relaunch with --session-id <id> to resume.")
    return "\n".join(lines)


def _rename_message(index: SessionIndex, session_id: str, rest: str) -> str:
    """Apply /rename through index validation; failures stay REPL replies."""
    if not rest:
        return "Usage: /rename <new title>"
    try:
        entry = index.rename(session_id, rest)
    except (ValueError, KeyError) as exc:
        return f"Cannot rename: {exc}"
    return f"Session renamed to '{entry['title']}'."


def _sessions_dir_for_index(index: SessionIndex) -> Path:
    """Sessions dir sibling of the index root (the main.py layout)."""
    from strands_harness.defaults import DEFAULT_SESSION_DIR

    return index.root.parent / Path(DEFAULT_SESSION_DIR).name


def _snapshot_ids(session_dir: str | Path | None) -> set[str]:
    """Snapshot dir names on disk (pure orphans included, junk excluded)."""
    if session_dir is None:
        return set()
    try:
        names = [p.name for p in Path(session_dir, "session").iterdir() if p.is_dir()]
    except OSError:
        return set()
    return {n for n in names if rich_stash_path(Path("."), n) is not None}


def _resolve_forget_target(
    index: SessionIndex, session_dir, target: str
) -> tuple[str | None, str | None]:
    """Resolve an id or unique prefix to a full session id."""
    known = {e["id"] for e in index.list_recent(limit=None)} | _snapshot_ids(
        session_dir
    )
    resolved, _err, matches = resolve_session_prefix(known, target)
    if resolved is not None:
        return (resolved, None)
    if len(matches) > 1:
        lines = [f"Ambiguous prefix {target!r} — matches:"]
        lines.extend(f"  {sid}" for sid in matches)
        return (None, "\n".join(lines))
    return (None, f"No session matches {target!r}. {_FORGET_USAGE}")


def _remove_snapshot_dir(session_dir: str | Path | None, session_id: str) -> None:
    """Delete one snapshot dir; guarded against traversal and outside roots."""
    if session_dir is None:
        return
    root = Path(session_dir, "session")
    candidate = root / session_id
    try:
        resolved = candidate.resolve()
        same_parent = resolved.parent == root.resolve()
    except OSError:
        return
    if not same_parent or resolved.name != session_id:
        return
    shutil.rmtree(resolved, ignore_errors=True)


def forget_session(
    index: SessionIndex,
    session_dir: str | Path | None,
    target: str,
    *,
    current_id: str | None = None,
) -> tuple[bool, str]:
    """Delete a session everywhere: snapshots, stash sidecar, index entry."""
    resolved, error = _resolve_forget_target(index, session_dir, target)
    if resolved is None:
        assert error is not None
        return (False, error)
    if current_id is not None and resolved == current_id:
        return (False, "Cannot forget the active session — switch away or exit first.")
    title = next(
        (
            e.get("title", "untitled")
            for e in index.list_recent(limit=None)
            if e["id"] == resolved
        ),
        None,
    )
    _remove_snapshot_dir(session_dir, resolved)
    stash = rich_stash_path(index.root, resolved)
    if stash is not None:
        try:
            stash.unlink(missing_ok=True)
        except OSError:
            pass
    index.forget(resolved)
    label = f"'{title}' [{resolved[:8]}]" if title is not None else resolved
    return (True, f"Forgot session {label}.")


def _forget_message(index: SessionIndex, session_id: str, rest: str) -> str:
    """Run /forget: typed explicit id, so no second confirmation."""
    if not rest:
        return _FORGET_USAGE
    _, reply = forget_session(
        index, _sessions_dir_for_index(index), rest.strip(), current_id=session_id
    )
    return reply


def _has_snapshot(session_dir: str | Path, session_id: str) -> bool:
    """True when a snapshot prefix exists for the id under the session dir."""
    try:
        return (Path(session_dir) / "session" / session_id).is_dir()
    except OSError:
        return False


def _picker_entries(index: SessionIndex, session_dir: str | Path | None):
    """Visible picker entries: recency order minus untrusted orphans."""
    entries = index.list_recent(limit=_PICKER_LIMIT)
    if session_dir is not None:
        entries = [e for e in entries if _has_snapshot(session_dir, e["id"])]
    return entries


def show_picker(
    index: SessionIndex, *, session_dir: str | Path | None = None
) -> str | None:
    """Numbered resume picker over recent sessions plus start-new (D-02)."""
    if sys.stdin.isatty():
        from strands_code_cli.ui.choice import radio_choice

        return _picker_tty_loop(index, session_dir, radio_choice)
    return _picker_typed_loop(index, session_dir)


def _picker_tty_loop(index: SessionIndex, session_dir, radio_choice) -> str | None:
    """Arrow-key resume picker with a nested delete flow."""
    while True:
        entries = _picker_entries(index, session_dir)
        if not entries:
            return None
        picked = radio_choice(
            "Recent sessions",
            [
                (
                    e["id"],
                    f"{sanitize_display(e.get('title', 'untitled'))} [{sanitize_display(e['id'])[:8]}]",
                )
                for e in entries
            ]
            + [(_SESSION_DELETE, "Delete a session…"), (None, "Start new session")],
            default=len(entries) + 1,
        )
        if isinstance(picked, str) and picked in {e["id"] for e in entries}:
            return picked
        if picked == _SESSION_DELETE:
            _picker_tty_delete(index, session_dir, entries, radio_choice)
            continue
        return None


def _picker_tty_delete(index: SessionIndex, session_dir, entries, radio_choice) -> None:
    """Nested delete picker + confirm; prints the forget reply."""
    target = radio_choice(
        "Delete a session",
        [
            (
                e["id"],
                f"{sanitize_display(e.get('title', 'untitled'))} [{sanitize_display(e['id'])[:8]}]",
            )
            for e in entries
        ]
        + [(None, "Cancel")],
        default=len(entries),
    )
    if not isinstance(target, str):
        return
    title = next(
        (e.get("title", "untitled") for e in entries if e["id"] == target), target
    )
    confirm = radio_choice(
        f"Delete '{sanitize_display(title)}' [{sanitize_display(target)[:8]}]?",
        [(_SESSION_DELETE_CONFIRM, "Delete permanently"), (None, "Cancel")],
        default=1,
    )
    if confirm != _SESSION_DELETE_CONFIRM:
        return
    _, reply = forget_session(index, session_dir, target)
    print_plain(console, reply)


def _picker_typed_loop(
    index: SessionIndex, session_dir: str | Path | None
) -> str | None:
    """Numbered resume picker with a nested delete flow (no tty)."""
    while True:
        entries = _picker_entries(index, session_dir)
        if not entries:
            return None
        print_plain(console, "Recent sessions:")
        for pos, entry in enumerate(entries, 1):
            print_plain(
                console,
                f"  {pos}. {sanitize_display(entry.get('title', 'untitled'))} [{sanitize_display(entry['id'])[:8]}]",
            )
        delete_at = len(entries) + 1
        print_plain(console, f"  {delete_at}. Delete a session…")
        print_plain(console, f"  {delete_at + 1}. Start new session")
        try:
            choice = typer.prompt("Select session", type=int, default=delete_at + 1)
        except (typer.Abort, EOFError):
            return None
        if 1 <= choice <= len(entries):
            return entries[choice - 1]["id"]
        if choice == delete_at:
            _picker_typed_delete(index, session_dir, entries, console)
            continue
        if choice == delete_at + 1:
            return None
        print_plain(console, f"Enter a number 1-{delete_at + 1}.")


def _picker_typed_delete(index, session_dir, entries, out_console) -> None:
    """Numbered delete picker + confirm; prints the forget reply."""
    print_plain(out_console, "Delete a session:")
    for pos, entry in enumerate(entries, 1):
        print_plain(
            out_console,
            f"  {pos}. {sanitize_display(entry.get('title', 'untitled'))} [{sanitize_display(entry['id'])[:8]}]",
        )
    print_plain(out_console, f"  {len(entries) + 1}. Cancel")
    try:
        choice = typer.prompt("Delete which", type=int, default=len(entries) + 1)
    except (typer.Abort, EOFError):
        return
    if not 1 <= choice <= len(entries):
        return
    target = entries[choice - 1]
    print_plain(
        out_console,
        f"Delete '{sanitize_display(target.get('title', 'untitled'))}' [{sanitize_display(target['id'])[:8]}]?",
    )
    print_plain(out_console, "  1. Delete permanently")
    print_plain(out_console, "  2. Cancel")
    try:
        confirm = typer.prompt("Confirm", type=int, default=2)
    except (typer.Abort, EOFError):
        return
    if confirm != 1:
        return
    _, reply = forget_session(index, session_dir, target["id"])
    print_plain(out_console, reply)
