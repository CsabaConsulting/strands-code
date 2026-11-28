"""Diff gate: wrapper ``write``/``edit`` tools with on-demand/auto modes (TOOL-02).

Mechanism (RESEARCH §4.2 option 2): app-level ``@tool`` functions carrying
the SAME names as the harness builtins, so the builtins must be pinned off
in the ``builtin_tools`` mapping (name-collision rule) and these wrappers
registered instead.

Each wrapper (a) resolves + confines paths via :mod:`strands_code_cli.policy.scope`,
(b) computes a stdlib ``difflib.unified_diff`` old-vs-new preview, (c)
consults the session ``DiffModeState`` mode — ``on-demand`` stashes pending
state as session-scoped sidecar JSON (``pending-<session_id>.json``) for
later ``/diff`` review, ``auto`` applies directly — and (d) re-reads before
apply so a stale-preview edit fails loudly (exact-once semantics), never
misapplies.

Advisory holes (documented, not closed here): shell redirection
(``echo > file``, ``sed -i``) and ``python_repl`` ``open()`` calls bypass
these wrappers; ``PolicyGateHandler`` mediates all tools.
"""

from __future__ import annotations

import asyncio
import difflib
import json
import threading
from pathlib import Path
from typing import Any, Awaitable, Callable

from strands import tool

from strands_code_cli.platform_io import (
    atomic_write_text,
    refuse_symlink,
    refuse_symlink_under_roots,
)
from strands_code_cli.policy.core import (
    _is_protected_skills_or_config_path,
    _is_sensitive_read_path,
    _is_sensitive_search_input,
)
from strands_code_cli.policy.scope import confine, resolve
from strands_code_cli.session.session_index import SESSION_ID_RE as _SESSION_ID_RE
from strands_code_cli.ui.console import sanitize_display

DIFF_MODES: tuple[str, ...] = ("on-demand", "auto")
MODES = DIFF_MODES
DEFAULT_MODE = "on-demand"
DIFF_USAGE = "Usage: /diff [on-demand|auto|show [path]|apply [path]|discard [path]]"
_PENDING_NAME = "pending.json"


class DiffModeState:
    """Session-sticky diff mode holder for /diff [on-demand|auto]."""

    VALID: tuple[str, ...] = DIFF_MODES

    def __init__(self, initial: str = DEFAULT_MODE) -> None:
        if initial not in self.VALID:
            raise ValueError(f"Unknown diff mode {initial!r}; expected {self.VALID}")
        self._mode = initial

    @property
    def mode(self) -> str:
        """Current active diff mode (``"on-demand"`` or ``"auto"``)."""
        return self._mode

    def set(self, target: str) -> str:
        """Switch session diff mode and return the user-facing reply."""
        norm = target.strip().lower()
        if norm not in self.VALID:
            raise ValueError(f"Unknown diff mode {target!r}; expected {self.VALID}")
        if norm == self._mode:
            return f"Diff mode unchanged ({self._mode})."
        self._mode = norm
        return f"Diff mode set to {self._mode}."

    def announce(self) -> str:
        """Return a status summary line for the current diff mode."""
        return f"Diff mode: {self._mode}."


AskCallable = Callable[[str], bool]
AsyncReader = Callable[[str], Awaitable[str | None]]
AsyncWriter = Callable[[str, str], Awaitable[None]]


# ---------------------------------------------------------------------------
# Diff rendering helpers (shared with the callback handler)
# ---------------------------------------------------------------------------


def unified_diff(old_text: str, new_text: str, path: str) -> str:
    """Compute a unified diff of old vs new file text for ``path``."""
    return "".join(
        difflib.unified_diff(
            old_text.splitlines(keepends=True),
            new_text.splitlines(keepends=True),
            fromfile=f"a/{path}",
            tofile=f"b/{path}",
        )
    )


def split_hunks(diff_text: str) -> list[str]:
    """Split a unified diff into per-hunk chunks (each keeps file headers)."""
    header: list[str] = []
    hunks: list[str] = []
    current: list[str] = []
    for line in diff_text.splitlines(keepends=True):
        if line.startswith("@@"):
            if current:
                hunks.append("".join(header + current))
            current = [line]
        elif current:
            current.append(line)
        else:
            header.append(line)
    if current:
        hunks.append("".join(header + current))
    return hunks if hunks else ([diff_text] if diff_text else [])


def preview_for_edit(path: str, old_str: str, new_str: str) -> str:
    """Render an ``edit`` preview diff from the old/new snippets alone."""
    old_text = old_str if old_str.endswith("\n") else old_str + "\n"
    new_text = new_str if new_str.endswith("\n") else new_str + "\n"
    return unified_diff(old_text, new_text, path)


def bounded_diff(diff_text: str, max_lines: int = 40) -> str:
    """Truncate a unified diff preview to at most ``max_lines`` lines."""
    if not diff_text or max_lines <= 0:
        return ""
    lines = diff_text.splitlines()
    if len(lines) <= max_lines:
        return "\n".join(lines)
    omitted = len(lines) - max_lines
    return "\n".join(
        [*lines[:max_lines], f"... ({omitted} more diff line(s) truncated)"]
    )


# ---------------------------------------------------------------------------
# Pending (on-demand) sidecar state
# ---------------------------------------------------------------------------


class PendingStore:
    """Sidecar-JSON stash of on-demand pending changes (session_index pattern).

    Fail-soft on read (missing/corrupt file loads as empty); fail-loud on
    tamper (symlinked roots or files raise ``ValueError``).

    Thread-safety audit outcome (LOOP-03): NOT proven safe — the lazy
    ``_entries`` load plus the read-modify-write ``stash``/``pop``/``clear``
    sequences race when the main and btw workers share one store (lost
    updates: two concurrent stashes can overwrite each other's ``_save``).
    One store is still shared (no per-agent stores); every public method
    holds ``_lock`` across load-mutate-save so each call is atomic.

    Args:
        root: Directory holding the pending JSON file (normally the session dir).
        session_id: Optional session identifier scoping the sidecar filename
            to ``pending-<session_id>.json`` (default None -> ``pending.json``).
    """

    def __init__(self, root: str | Path, *, session_id: str | None = None) -> None:
        raw = Path(root)
        refuse_symlink(raw, "pending store root", max_ancestors=1)
        if session_id is not None:
            if not session_id or not _SESSION_ID_RE.fullmatch(session_id):
                raise ValueError(
                    f"session_id is not a valid pending-store identifier: {session_id!r}"
                )
            self._filename = f"pending-{session_id}.json"
        else:
            self._filename = _PENDING_NAME
        self.root = raw
        self._entries: dict[str, dict[str, Any]] | None = None
        self._lock = threading.Lock()

    def _path(self) -> Path:
        return self.root / self._filename

    def _ensure_loaded(self) -> None:
        with self._lock:
            self._load_locked()

    def _load_locked(self) -> None:
        """File load; the caller holds :attr:`_lock`."""
        if self._entries is not None:
            return
        self._entries = {}
        path = self._path()
        refuse_symlink(path, "pending store", max_ancestors=2)
        if not path.exists():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(data, dict):
            self._entries = {str(k): v for k, v in data.items() if isinstance(v, dict)}

    def _save(self) -> None:
        with self._lock:
            self._save_locked()

    def _save_locked(self) -> None:
        """Sidecar write; the caller holds :attr:`_lock`."""
        assert self._entries is not None
        path = self._path()
        atomic_write_text(
            path,
            json.dumps(self._entries, indent=2),
            mode=0o600,
            dir_mode=0o700,
            refuse_ancestors=2,
            label="pending store",
        )

    def stash(self, path: str, old_text: str | None, new_text: str, op: str) -> None:
        """Record a pending change for later ``/diff`` review."""
        with self._lock:
            self._load_locked()
            assert self._entries is not None
            self._entries[path] = {"old_text": old_text, "new_text": new_text, "op": op}
            self._save_locked()

    def list(self) -> dict[str, dict[str, Any]]:
        """Return all pending changes keyed by absolute path."""
        with self._lock:
            self._load_locked()
            assert self._entries is not None
            return dict(self._entries)

    def pop(self, path: str) -> dict[str, Any] | None:
        """Remove and return one pending change, if present."""
        with self._lock:
            self._load_locked()
            assert self._entries is not None
            entry = self._entries.pop(path, None)
            self._save_locked()
            return entry

    def clear(self) -> None:
        """Drop all pending changes."""
        with self._lock:
            self._entries = {}
            self._save_locked()


# ---------------------------------------------------------------------------
# Session binding (so the router can reach the session's store without
# changing the dispatch tri-state signature)
# ---------------------------------------------------------------------------

_bound_stores: dict[str, PendingStore] = {}


def bind_session(session_id: str, store: PendingStore) -> None:
    """Bind a session id to its pending store (wired by the entry path)."""
    _bound_stores[session_id] = store


def store_for(session_id: str) -> PendingStore | None:
    """Return the pending store bound to ``session_id``, if any."""
    return _bound_stores.get(session_id)


# ---------------------------------------------------------------------------
# Filesystem adapters (used by /diff review; in-turn tools use the sandbox)
# ---------------------------------------------------------------------------


async def _fs_read(path: str) -> str | None:
    try:
        return await asyncio.to_thread(Path(path).read_text, encoding="utf-8")
    except FileNotFoundError:
        return None


async def _fs_write(path: str, content: str) -> None:
    await asyncio.to_thread(
        atomic_write_text,
        Path(path),
        content,
        mode=None,
        dir_mode=None,
        refuse_ancestors=0,
        label="target file",
    )


# ---------------------------------------------------------------------------
# Core gate logic (async; shared by the tools and /diff review)
# ---------------------------------------------------------------------------


async def _current_text(
    path: str, reader: AsyncReader | None, tool_context: Any
) -> str | None:
    if reader is not None:
        return await reader(path)
    if tool_context is not None:
        try:
            return await tool_context.agent.sandbox.read_text(path)
        except Exception:
            return None
    return await _fs_read(path)


async def _persist_text(
    path: str, content: str, writer: AsyncWriter | None, tool_context: Any
) -> None:
    if writer is not None:
        await writer(path, content)
        return
    if tool_context is not None:
        await tool_context.agent.sandbox.write_text(path, content)
        return
    await _fs_write(path, content)


def _policy_roots(cwd: str | Path, tool_name: str | None = None) -> list[Path]:
    """Allow-rule-granted roots for union confinement (best-effort).

    Lazy import keeps this module free of a hard policy dependency;
    any failure yields no extras (fail-closed to default roots).
    """
    try:
        from strands_code_cli.policy.core import PolicyConfig
        from strands_code_cli.policy.scope import effective_roots

        return [
            r for r in effective_roots(cwd, PolicyConfig.load(), tool_name=tool_name)
        ]
    except Exception:
        return []


async def _gate_and_apply(
    *,
    op: str,
    raw_path: str,
    old_text: str | None,
    new_text: str,
    preview: str,
    cwd: str | Path,
    get_mode: Callable[[], str],
    ask: AskCallable | None,
    store: PendingStore | None,
    reader: AsyncReader | None,
    writer: AsyncWriter | None,
    tool_context: Any,
    gate_active: bool = False,
) -> str:
    """Run one gated mutation: scope-check, preview, mode branch, guarded apply.

    Policy match runs BEFORE confinement (risk 6): the path is confined
    against the union of cwd + /tmp + allow-rule-granted roots so an
    outside path with a covering allow rule is admitted.
    """
    confined = confine(resolve(raw_path, cwd), cwd, _policy_roots(cwd, op))
    path = str(confined)
    mode = get_mode()
    if mode not in MODES:
        mode = DEFAULT_MODE
    if mode == "on-demand":
        if store is None:
            raise ValueError("on-demand mode needs a pending store")
        # Snapshot current content for the later TOCTOU check.
        seen = await _current_text(path, reader, tool_context)
        store.stash(path, seen if seen is not None else old_text, new_text, op)
        return f"Stashed {op} to {path} for /diff review ({len(store.list())} pending)."
    # auto: re-read, then exact-once apply.
    seen = await _current_text(path, reader, tool_context)
    if old_text is not None and seen is not None and seen != old_text:
        raise ValueError(
            f"Refusing {op} to {path}: file changed since preview; re-read and retry."
        )
    await _persist_text(path, new_text, writer, tool_context)
    return f"Applied {op} to {path}."


def _validate_stashed_target(
    target: str, base: Path, op: str
) -> tuple[str, str | None]:
    """Re-verify symlink, scope, protected-path, and policy deny before /diff apply."""
    from strands_code_cli.policy.core import Deny, PolicyConfig, decide
    from strands_code_cli.policy.scope import effective_roots

    resolved = resolve(target, base)
    safe_target = sanitize_display(target)
    try:
        policy = PolicyConfig.load(repo_path=base / ".agent" / "policy.toml")
    except ValueError as exc:
        return str(resolved), f"{safe_target}: {sanitize_display(exc)}; kept pending."
    extra_roots = list(effective_roots(base, policy, tool_name=op))
    try:
        refuse_symlink_under_roots(
            resolved, (base, Path("/tmp"), *extra_roots), f"stashed {op} target"
        )
        confine(resolved, base, extra_roots)
    except ValueError as exc:
        return str(resolved), f"{safe_target}: {sanitize_display(exc)}; kept pending."
    if _is_protected_skills_or_config_path(str(resolved), base):
        return (
            str(resolved),
            f"{safe_target}: protected path cannot be auto-applied from stash; kept pending.",
        )
    verdict = decide(op, {"path": str(resolved)}, policy, cwd=base)
    if isinstance(verdict, Deny):
        return (
            str(resolved),
            f"{safe_target}: {sanitize_display(verdict.reason)}; kept pending.",
        )
    return str(resolved), None


async def _apply_one_stashed_entry(
    target: str,
    entry: dict[str, Any] | None,
    *,
    base: Path,
    store: PendingStore,
    read: AsyncReader,
    write: AsyncWriter,
) -> tuple[bool, str]:
    """Validate and apply one stashed target, returning ``(ok, message)``."""
    safe_target = sanitize_display(target)
    if entry is None:
        return (False, f"{safe_target}: no pending change.")
    op = str(entry.get("op", "write"))
    resolved_target, err = _validate_stashed_target(target, base, op)
    if err is not None:
        return (False, err)
    if await read(resolved_target) != entry.get("old_text"):
        return (False, f"{safe_target}: file changed since preview; kept pending.")
    await write(resolved_target, entry["new_text"])
    store.pop(target)
    return (True, f"Applied {safe_target}.")


async def apply_stashed(
    store: PendingStore,
    path: str | None = None,
    *,
    reader: AsyncReader | None = None,
    writer: AsyncWriter | None = None,
    cwd: str | Path | None = None,
) -> str:
    """Apply stashed on-demand changes (``/diff apply [path]``).

    Re-validates symlink, scope, protected-path, and exact-once content
    preconditions per file before writing; stale or unsafe entries are kept
    pending.
    """
    entries = store.list()
    targets = [path] if path is not None else sorted(entries)
    if not targets:
        return "No pending changes."
    base = Path(cwd) if cwd is not None else Path.cwd()
    read = reader or _fs_read
    write = writer or _fs_write
    applied: list[str] = []
    failed: list[str] = []
    for target in targets:
        ok, msg = await _apply_one_stashed_entry(
            target,
            entries.get(target),
            base=base,
            store=store,
            read=read,
            write=write,
        )
        (applied if ok else failed).append(msg)
    return "\n".join(applied + failed)


# ---------------------------------------------------------------------------
# Wrapper tool factories
# ---------------------------------------------------------------------------


def make_gated_write(
    *,
    cwd: str | Path,
    get_mode: Callable[[], str] | None = None,
    ask: AskCallable | None = None,
    store: PendingStore | None = None,
    reader: AsyncReader | None = None,
    writer: AsyncWriter | None = None,
    gate_active: bool = False,
):
    """Build the gated ``write`` wrapper (same name as the builtin it replaces)."""
    if get_mode is None:
        get_mode = lambda: DEFAULT_MODE  # noqa: E731

    @tool(name="write", context="tool_context")
    async def gated_write(path: str, content: str, tool_context: Any = None) -> str:
        """Write a file, creating it or overwriting it, subject to /diff review.

        Args:
            path: Absolute path, or relative to the working directory.
            content: The full file content to write.
        """
        old_text = await _current_text(
            str(confine(resolve(path, cwd), cwd, _policy_roots(cwd, "write"))),
            reader,
            tool_context,
        )
        preview = unified_diff(old_text or "", content, path)
        return await _gate_and_apply(
            op="write",
            raw_path=path,
            old_text=old_text,
            new_text=content,
            preview=preview,
            cwd=cwd,
            get_mode=get_mode,
            ask=ask,
            store=store,
            reader=reader,
            writer=writer,
            tool_context=tool_context,
            gate_active=gate_active,
        )

    return gated_write


def make_gated_edit(
    *,
    cwd: str | Path,
    get_mode: Callable[[], str] | None = None,
    ask: AskCallable | None = None,
    store: PendingStore | None = None,
    reader: AsyncReader | None = None,
    writer: AsyncWriter | None = None,
    gate_active: bool = False,
):
    """Build the gated ``edit`` wrapper (same name as the builtin it replaces)."""
    if get_mode is None:
        get_mode = lambda: DEFAULT_MODE  # noqa: E731

    @tool(name="edit", context="tool_context")
    async def gated_edit(
        path: str, old_str: str, new_str: str, tool_context: Any = None
    ) -> str:
        """Replace an exact string in a file, subject to /diff review.

        Args:
            path: Absolute path, or relative to the working directory.
            old_str: Exact text to find. Must be unique within the file.
            new_str: Replacement text.
        """
        confined = confine(resolve(path, cwd), cwd, _policy_roots(cwd, "edit"))
        current = await _current_text(str(confined), reader, tool_context)
        if current is None:
            raise ValueError(f"Cannot edit {confined}: file does not exist.")
        occurrences = current.count(old_str)
        if occurrences == 0:
            raise ValueError(f"old_str did not appear verbatim in {confined}.")
        if occurrences > 1:
            raise ValueError(
                f"old_str appears {occurrences} times in {confined}; make it unique."
            )
        new_text = current.replace(old_str, new_str, 1)
        preview = unified_diff(current, new_text, path)
        return await _gate_and_apply(
            op="edit",
            raw_path=path,
            old_text=current,
            new_text=new_text,
            preview=preview,
            cwd=cwd,
            get_mode=get_mode,
            ask=ask,
            store=store,
            reader=reader,
            writer=writer,
            tool_context=tool_context,
            gate_active=gate_active,
        )

    return gated_edit


def _filter_sensitive_search_hits(output: str, base: Path) -> str:
    """Filter sensitive secret/git-config paths from unapproved bare search hits."""
    kept: list[str] = []
    omitted = 0
    for line in output.splitlines():
        path_part = line.partition(":")[0]
        if path_part and (
            _is_sensitive_read_path(path_part, base)
            or Path(path_part).as_posix().endswith("/.git/config")
            or path_part == ".git/config"
        ):
            omitted += 1
            continue
        kept.append(line)
    if omitted:
        kept.append(
            f"[{omitted} match(es) in sensitive files omitted; specify explicit path to request approval]"
        )
    return "\n".join(kept) if kept else "No matches found."


def make_safe_search_tool(*, cwd: str | Path):
    """Build CLI ``search`` wrapper guarding fallback dotfile scans (D-24 bridge).

    # Upstream: aws-samples/sample-strands-code-agent — _fallback_search rglob
    # walks dotfiles (.env, .git/config) when rg is absent or returns exit 2.
    """
    from strands_code_agent.search_tool import run_search

    base = Path(cwd)

    @tool(name="search")
    def safe_search(
        pattern: str,
        path: str | None = None,
        file_glob: str | None = None,
        limit: int = 50,
    ) -> str:
        """Lexical code search over the repo (ripgrep, stdlib fallback, no index).

        Args:
            pattern: Regex to search for (required, non-empty).
            path: File or directory to search under (default: working directory).
            file_glob: Optional glob limiting filenames (e.g. "*.py").
            limit: Maximum hits returned (default 50).
        """
        output = run_search(
            pattern, path=path, file_glob=file_glob, limit=limit, cwd=base
        )
        explicit_sensitive = _is_sensitive_search_input(
            {"path": path or "", "file_glob": file_glob or ""}, base
        )
        if explicit_sensitive or output in ("No matches found.", "search timed out."):
            return output
        return _filter_sensitive_search_hits(output, base)

    return safe_search
