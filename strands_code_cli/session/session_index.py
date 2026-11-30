"""Sidecar session title index — CLI presentation state only.

Snapshot blobs under the session dir are SDK-owned; titles, rename state,
and recency timestamps live here, keyed by session id. This module never
reads or writes snapshot blob content.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, TypeVar

try:
    import fcntl
except ImportError:  # non-POSIX platforms
    fcntl = None  # type: ignore[assignment]

from strands._identifier import Identifier
from strands.session.snapshot_session_manager import validate_identifier

from strands_code_cli.platform_io import (
    atomic_write_text,
    ensure_private_dir,
    refuse_symlink,
)

_INDEX_NAME = "index.json"
_LOCK_NAME = "index.lock"
_TITLE_MAX_CHARS = 120
_RICH_STASH_DIRNAME = "rich_history"
SESSION_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
MAX_SESSION_ID_LEN = 128

_T = TypeVar("_T")


def _updated_at_sort_key(item: tuple[str, dict[str, Any]]) -> str:
    """Coerce non-string ``updated_at`` values to ``""`` for safe sorting."""
    val = item[1].get("updated_at")
    return val if isinstance(val, str) else ""


def validate_session_id(value: str) -> str:
    """Run a CLI-supplied id through the SDK identifier validator.

    Raises:
        ValueError: When the id is malformed (separators, blank, dot-segments,
            excessive length, or characters outside ``[A-Za-z0-9._-]``).
    """
    checked = validate_identifier(value, Identifier.SESSION)
    if (
        not checked.strip()
        or checked in (".", "..")
        or len(checked) > MAX_SESSION_ID_LEN
        or not SESSION_ID_RE.fullmatch(checked)
    ):
        raise ValueError(f"session_id is not a valid session identifier: {value!r}")
    return checked


def _utcnow() -> str:
    """Current UTC time as an ISO-8601 string."""
    return datetime.now(timezone.utc).isoformat()


def rich_stash_path(index_root: Path, session_id: str) -> Path | None:
    """Sidecar path for the persisted thinking stash (None when unsafe).

    CLI-owned state next to the session index — never inside a snapshot
    blob. Over-strict id characters fail soft (no stash) rather than
    risking path traversal through a user-supplied session id.
    """
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", session_id):
        return None
    return Path(index_root) / _RICH_STASH_DIRNAME / f"{session_id}.json"


class SessionIndex:
    """JSON sidecar mapping session ids to titles and timestamps.

    Fail-soft on read: a missing or corrupt index loads as empty, never
    raises. Fail-loud on tamper: symlinked roots or index files raise
    ``ValueError`` instead of being followed.

    Args:
        root: Directory holding ``index.json``. Created with ``0o700``
            permissions when absent.
    """

    def __init__(self, root: str | Path) -> None:
        raw = Path(root)
        self.root = ensure_private_dir(
            raw, "session index root", mode=0o700, max_ancestors=1
        )
        self._entries: dict[str, dict[str, Any]] | None = None

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def _index_path(self) -> Path:
        """Path of the sidecar file (never inside a snapshot blob)."""
        return self.root / _INDEX_NAME

    @contextmanager
    def _index_lock(self) -> Iterator[None]:
        """Advisory exclusive lock over sibling ``index.lock`` (0o600, symlink-refused)."""
        lock_path = self.root / _LOCK_NAME
        refuse_symlink(lock_path, "session index lock", max_ancestors=2)
        fd = os.open(
            lock_path,
            os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        try:
            if hasattr(os, "fchmod"):
                os.fchmod(fd, 0o600)
            else:
                os.chmod(lock_path, 0o600)
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                yield
            finally:
                if fcntl is not None:
                    fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

    def _read_entries_from_disk(self) -> dict[str, dict[str, Any]]:
        """Read and normalize ``index.json`` from disk, failing soft on corrupt JSON."""
        path = self._index_path()
        refuse_symlink(path, "session index", max_ancestors=2)
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict):
            return {}
        entries = {
            str(sid): entry for sid, entry in data.items() if isinstance(entry, dict)
        }
        for entry in entries.values():
            entry.setdefault("renamed_by_user", False)
        return entries

    def _ensure_loaded(self) -> None:
        self._entries = self._read_entries_from_disk()

    def _save(self) -> None:
        assert self._entries is not None
        path = self._index_path()
        atomic_write_text(
            path,
            json.dumps(self._entries, indent=2),
            mode=0o600,
            dir_mode=0o700,
            refuse_ancestors=2,
            label="session index",
        )

    def _mutate_entry(
        self, mutator: Callable[[dict[str, dict[str, Any]]], tuple[bool, _T]]
    ) -> _T:
        """Reload ``index.json`` under ``index.lock``, apply ``mutator``, and save."""
        with self._index_lock():
            entries = self._read_entries_from_disk()
            changed, result = mutator(entries)
            self._entries = entries
            if changed:
                self._save()
            return result

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------

    def mint(self, title: str = "untitled") -> str:
        """Create a new session entry with a fresh UUID.

        Args:
            title: Initial title; replaced by rename/update_title later.

        Returns:
            The new session id.
        """
        cleaned_title = self._validate_title(title)

        def _apply(entries: dict[str, dict[str, Any]]) -> tuple[bool, str]:
            session_id = str(uuid.uuid4())
            now = _utcnow()
            entries[session_id] = {
                "title": cleaned_title,
                "created_at": now,
                "updated_at": now,
                "renamed_by_user": False,
            }
            return (True, session_id)

        return self._mutate_entry(_apply)

    def ensure(self, session_id: str) -> dict[str, Any]:
        """Register a session id if unknown and bump its recency stamp."""
        self._validate_id(session_id)

        def _apply(entries: dict[str, dict[str, Any]]) -> tuple[bool, dict[str, Any]]:
            entry = entries.get(session_id)
            now = _utcnow()
            if entry is None:
                entry = {
                    "title": "untitled",
                    "created_at": now,
                    "updated_at": now,
                    "renamed_by_user": False,
                }
                entries[session_id] = entry
            else:
                entry["updated_at"] = now
            return (True, {"id": session_id, **entry})

        return self._mutate_entry(_apply)

    def list_recent(self, limit: int | None = None) -> list[dict[str, Any]]:
        """List known sessions ordered by recency (newest first)."""
        self._ensure_loaded()
        assert self._entries is not None
        ordered = sorted(
            self._entries.items(),
            key=_updated_at_sort_key,
            reverse=True,
        )
        if limit is not None:
            ordered = ordered[:limit]
        return [{"id": sid, **entry} for sid, entry in ordered]

    def forget(self, session_id: str) -> bool:
        """Drop a session entry entirely (the /forget core).

        Removes the title/recency record and persists. Snapshot blobs and
        sidecars live outside the index; the caller deletes those.

        Returns:
            True when an entry existed, False for unknown ids.
        """

        def _apply(entries: dict[str, dict[str, Any]]) -> tuple[bool, bool]:
            if session_id not in entries:
                return (False, False)
            del entries[session_id]
            return (True, True)

        return self._mutate_entry(_apply)

    def rename(self, session_id: str, title: str) -> dict[str, Any]:
        """Rename a known session; marks it user-named so auto-title backs off.

        Raises ``KeyError`` when unknown, ``ValueError`` on invalid titles.
        """

        def _apply(entries: dict[str, dict[str, Any]]) -> tuple[bool, dict[str, Any]]:
            if session_id not in entries:
                raise KeyError(f"Unknown session id: {session_id}")
            entries[session_id]["title"] = self._validate_title(title)
            entries[session_id]["renamed_by_user"] = True
            entries[session_id]["updated_at"] = _utcnow()
            return (True, {"id": session_id, **entries[session_id]})

        return self._mutate_entry(_apply)

    def model_of(self, session_id: str) -> str | None:
        """Return the last persisted model id for ``session_id``, or None."""
        self._ensure_loaded()
        assert self._entries is not None
        entry = self._entries.get(session_id)
        if not isinstance(entry, dict):
            return None
        model = entry.get("model")
        return model.strip() if isinstance(model, str) and model.strip() else None

    def set_model(self, session_id: str, model_id: str) -> None:
        """Persist the active model id for ``session_id`` across resumes."""
        if not isinstance(model_id, str) or not model_id.strip():
            return
        cleaned = model_id.strip()

        def _apply(entries: dict[str, dict[str, Any]]) -> tuple[bool, None]:
            if session_id not in entries:
                return (False, None)
            if entries[session_id].get("model") == cleaned:
                return (False, None)
            entries[session_id]["model"] = cleaned
            entries[session_id]["updated_at"] = _utcnow()
            return (True, None)

        self._mutate_entry(_apply)

    def update_title(self, session_id: str, title: str) -> dict[str, Any]:
        """Model auto-title path; never overwrites a manual rename (D-04)."""

        def _apply(entries: dict[str, dict[str, Any]]) -> tuple[bool, dict[str, Any]]:
            if session_id not in entries:
                raise KeyError(f"Unknown session id: {session_id}")
            if entries[session_id].get("renamed_by_user"):
                return (False, {"id": session_id, **entries[session_id]})
            entries[session_id]["title"] = self._validate_title(title)
            entries[session_id]["updated_at"] = _utcnow()
            return (True, {"id": session_id, **entries[session_id]})

        return self._mutate_entry(_apply)

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

    @staticmethod
    def _validate_id(session_id: str) -> str:
        """Reject empty ids; ids are dict keys, never path segments."""
        if not session_id or not session_id.strip():
            raise ValueError("session_id must be a non-empty string")
        return session_id

    @staticmethod
    def _validate_title(title: str) -> str:
        """Validate titles (T-02-01): reject blanks and path separators, cap length."""
        if not title or not title.strip():
            raise ValueError("title must be a non-empty string")
        cleaned = title.strip()
        if any(sep in cleaned for sep in ("/", "\\", "\x00")):
            raise ValueError("title must not contain path separators")
        return cleaned[:_TITLE_MAX_CHARS]


def resolve_session_prefix(
    known: set[str], target: str
) -> tuple[str | None, str | None, list[str]]:
    """Resolve an exact session id or a unique prefix against ``known`` ids.

    Returns ``(resolved_id, error_message, matches)``:
    - Exact match: ``(target, None, [])``
    - Unique prefix: ``(matches[0], None, matches)``
    - Ambiguous prefix: ``(None, msg, matches)``
    - No match: ``(None, None, [])``
    """
    if target in known:
        return (target, None, [])
    if not target:
        return (None, None, [])
    matches = sorted(sid for sid in known if sid.startswith(target))
    if len(matches) == 1:
        return (matches[0], None, matches)
    if len(matches) > 1:
        preview = ", ".join(matches[:5])
        suffix = f" (+{len(matches) - 5} more)" if len(matches) > 5 else ""
        return (
            None,
            f"Ambiguous session prefix {target!r}: matches {preview}{suffix}.",
            matches,
        )
    return (None, None, [])
