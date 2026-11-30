"""Shared atomic file persistence, symlink refusal & directory helpers (D-06).

Dependency-free stdlib leaf imported across config, policy, routing, memory,
cost, session, loop, entry, and sandbox modules.
"""

from __future__ import annotations

import os
import re
import tempfile
import unicodedata
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, NoReturn

APP_CONFIG_DIR_NAME = "strands-code"
TRUTHY: frozenset[str] = frozenset({"1", "true", "yes"})
REGION_RE = re.compile(r"^[a-z]{2}(-[a-z0-9]+)+-\d+$")

_REFUSED_ROOTS: frozenset[Path] = frozenset(
    Path(p)
    for p in (
        "/",
        "/usr",
        "/bin",
        "/sbin",
        "/lib",
        "/lib64",
        "/etc",
        "/tmp",
        "/var",
        "/dev",
        "/proc",
        "/sys",
    )
)


def _read_process_umask() -> int:
    """Read current process umask thread-safely without mutating global state."""
    try:
        for line in Path("/proc/self/status").read_text(encoding="utf-8").splitlines():
            if line.startswith("Umask:"):
                return int(line.split(":", 1)[1].strip(), 8)
    except (OSError, ValueError):
        pass
    return 0o022


def refuse_symlink(
    path: Path | str, label: str = "path", *, max_ancestors: int = 1
) -> None:
    """Raise ``ValueError`` when ``path`` or up to ``max_ancestors`` parents is a symlink."""
    cur = Path(path)
    for step in range(max_ancestors + 1):
        if step > 0 and (cur == cur.parent or cur in _REFUSED_ROOTS):
            break
        if cur.is_symlink():
            if step == 0:
                raise ValueError(f"Refusing symlink {label}: {cur}")
            raise ValueError(f"Refusing symlink parent for {label}: {cur}")
        cur = cur.parent


def _root_stop_set(roots: Iterable[Path | str]) -> set[Path]:
    """Collect raw and realpath-resolved stop boundaries for ``roots``."""
    stop: set[Path] = set()
    for root in roots:
        rpath = Path(root)
        stop.add(rpath)
        try:
            stop.add(Path(os.path.realpath(rpath)))
        except OSError:
            pass
    return stop


def refuse_symlink_under_roots(
    path: Path | str,
    roots: Iterable[Path | str],
    label: str = "path",
) -> None:
    """Refuse symlinks on ``path`` and every ancestor down from matching ``roots``."""
    target = Path(path)
    if target.is_symlink():
        raise ValueError(f"Refusing symlink {label}: {target}")
    stop = _root_stop_set(roots)
    cur = target.parent
    checked_parent = False
    hit_stop = False
    while cur != cur.parent:
        if cur in stop:
            hit_stop = True
            break
        if cur.is_symlink():
            raise ValueError(f"Refusing symlink parent for {label}: {cur}")
        checked_parent = True
        if cur in _REFUSED_ROOTS:
            break
        cur = cur.parent
    if not checked_parent and not hit_stop:
        refuse_symlink(target, label, max_ancestors=1)


def ensure_private_dir(
    path: Path | str,
    label: str = "directory",
    *,
    mode: int = 0o700,
    max_ancestors: int = 1,
) -> Path:
    """Refuse symlinks on target and ancestors, create directory, and apply ``mode``."""
    target = Path(path)
    refuse_symlink(target, label, max_ancestors=max_ancestors)
    target.mkdir(parents=True, exist_ok=True)
    os.chmod(target, mode)
    return Path(os.path.realpath(target))


def atomic_write_text(
    path: Path | str,
    content: str,
    *,
    mode: int | None = 0o600,
    dir_mode: int | None = 0o700,
    refuse_ancestors: int = 1,
    label: str | None = None,
) -> Path:
    """Atomically write UTF-8 text via ``mkstemp`` in ``path.parent`` + ``os.replace``.

    Private state files keep ``mode=0o600`` and ``dir_mode=0o700``; git-tracked
    repo files pass ``mode=None`` to apply process umask-masked standard readable
    permissions (``0o664 & ~umask``, never world-writable even under ``umask 0o000``)
    without mutating global ``os.umask()``.
    """
    target = Path(path)
    refuse_symlink(
        target,
        label if label is not None else target.name,
        max_ancestors=refuse_ancestors,
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    if dir_mode is not None:
        os.chmod(target.parent, dir_mode)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=target.parent
    )
    tmp_path = Path(tmp_name)
    file_mode = mode if mode is not None else (0o664 & ~_read_process_umask())
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.chmod(tmp_path, file_mode)
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return target


def _is_unsafe_char(
    ch: str,
    *,
    allow_whitespace: bool,
    allowed_cc: frozenset[str],
    forbidden: frozenset[str],
) -> bool:
    code = ord(ch)
    if 0xD800 <= code <= 0xDFFF or ch in forbidden:
        return True
    if ch in allowed_cc:
        return False
    if unicodedata.category(ch) in ("Cc", "Cf"):
        return True
    return ch.isspace() and not (allow_whitespace and ch == " ")


def has_unsafe_chars(
    text: str,
    *,
    allow_whitespace: bool = False,
    allow_newlines: bool = False,
    allow_tabs: bool = False,
    forbid_chars: str = "",
) -> bool:
    """Return True when ``text`` contains unsafe Cc/Cf controls, surrogates, or forbidden chars."""
    allowed_cc = frozenset(("\r", "\n") if allow_newlines else ()) | frozenset(
        ("\t",) if allow_tabs else ()
    )
    forbidden = frozenset(forbid_chars) if forbid_chars else frozenset()
    return any(
        _is_unsafe_char(
            ch,
            allow_whitespace=allow_whitespace,
            allowed_cc=allowed_cc,
            forbidden=forbidden,
        )
        for ch in text
    )


def reject_json_constant(value: str) -> NoReturn:
    """Reject non-standard NaN/Infinity constants inside strict ``json.loads``."""
    raise ValueError(f"Non-standard JSON constant {value!r} is not allowed")


def nonempty_env(name: str, env: Mapping[str, str] | None = None) -> bool:
    """Return True when ``name`` is set to a non-whitespace string in ``env``."""
    source = os.environ if env is None else env
    val = source.get(name)
    return isinstance(val, str) and bool(val.strip())


def is_in_strands_box(env: Mapping[str, str] | None = None) -> bool:
    """Return True when running inside Strands Box (``STRANDS_BOX`` truthy)."""
    source = os.environ if env is None else env
    raw = source.get("STRANDS_BOX", "")
    return isinstance(raw, str) and raw.strip().lower() in TRUTHY


def disable_cwd_dotenv() -> None:
    """Block implicit CWD .env auto-loading in third-party dependencies (T-14-02).

    ``smolagents.remote_executors`` and ``litellm._process_defaults`` invoke
    ``dotenv.load_dotenv()`` on import, letting an untrusted repository ``.env``
    populate credential and endpoint env vars silently into ``os.environ``.
    Explicit ``dotenv_path`` or ``stream`` loads still delegate normally.
    """
    try:
        import dotenv
        import dotenv.main as dotenv_main
    except ImportError:
        return

    original = dotenv_main.load_dotenv
    if not getattr(original, "_strands_code_cwd_guarded", False):

        def _guarded_load_dotenv(
            dotenv_path: Any = None,
            stream: Any = None,
            *args: Any,
            **kwargs: Any,
        ) -> bool:
            if dotenv_path is None and stream is None:
                return False
            return bool(original(dotenv_path, stream, *args, **kwargs))

        _guarded_load_dotenv._strands_code_cwd_guarded = True  # type: ignore[attr-defined]
        dotenv.load_dotenv = _guarded_load_dotenv
        dotenv_main.load_dotenv = _guarded_load_dotenv

    original_values = dotenv_main.dotenv_values
    if not getattr(original_values, "_strands_code_cwd_guarded", False):

        def _guarded_dotenv_values(
            dotenv_path: Any = None,
            stream: Any = None,
            *args: Any,
            **kwargs: Any,
        ) -> dict[str, Any]:
            if dotenv_path is None and stream is None:
                return {}
            return dict(original_values(dotenv_path, stream, *args, **kwargs))

        _guarded_dotenv_values._strands_code_cwd_guarded = True  # type: ignore[attr-defined]
        dotenv.dotenv_values = _guarded_dotenv_values
        dotenv_main.dotenv_values = _guarded_dotenv_values
