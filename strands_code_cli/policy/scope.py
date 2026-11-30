"""Default filesystem scope for file tools: cwd + subdirs + /tmp (D-07).

The harness builtins (``read``/``write``/``edit``) only require absolute
paths without ``..`` segments — they do not confine writes to the working
directory. This module adds that confinement in app code so a cwd-centric
REPL cannot touch sibling repos.

Shell commands pass through unscoped (D-06 full shell); shell redirection
(``echo > file``, ``sed -i``) and ``python_repl`` ``open()`` calls bypass
both this guard and the :mod:`strands_code_cli.policy.diff_gate` review gate.
That bypass is a documented advisory — airtight mediation of every tool
is Phase 3 (TOOL-03) work, not closed here.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Iterable


def resolve(path: str | Path, cwd: str | Path) -> Path:
    """Map a REPL-supplied path to an absolute path against the REPL cwd.

    Relative paths resolve against ``cwd``; absolute paths pass through.
    ``~`` is expanded. Call this BEFORE the harness absolute-path check
    so cwd-centric input stops erroring.
    """
    text = os.path.expanduser(str(path))
    candidate = Path(text)
    if not candidate.is_absolute():
        candidate = Path(cwd) / candidate
    return candidate


def confine(
    path: str | Path, cwd: str | Path, extra_roots: Iterable[str | Path] = ()
) -> Path:
    """Admit ``cwd`` + subdirs, ``/tmp`` + subdirs, plus policy-granted roots.

    Symlinks are resolved (``realpath``) so a link inside scope pointing
    outside is refused, as are ``..`` escapes and sibling directories.
    Policy match runs BEFORE confinement (risk 6): pass
    ``effective_roots(cwd, policy)`` extras so an allow rule for an
    outside path grants roots the confiner then admits.

    Raises:
        ValueError: Naming the allowed roots when the path is out of scope.
    """
    roots = (Path(cwd), Path("/tmp"), *(Path(r) for r in extra_roots))
    # realpath resolves symlinks even when the leaf does not exist yet.
    canonical = Path(os.path.realpath(resolve(path, cwd)))
    for root in roots:
        real_root = Path(os.path.realpath(root))
        if canonical == real_root or real_root in canonical.parents:
            return canonical
    allowed = ", ".join(str(r) for r in roots)
    raise ValueError(f"Path {canonical} is outside the allowed roots: {allowed}")


def _first_glob_index(text: str) -> int:
    """Return earliest index of ``*``, ``?``, or ``[`` in ``text``, or ``len(text)``."""
    cut = len(text)
    for char in ("*", "?", "["):
        pos = text.find(char)
        if pos != -1:
            cut = min(cut, pos)
    return cut


def _rule_base_dir(pattern: str) -> Path | None:
    """Base path of an absolute/tilde allow rule, never widening exact files or prefix globs."""
    expanded = os.path.expanduser(pattern)
    if not Path(expanded).is_absolute():
        return None
    cut = _first_glob_index(expanded)
    if cut == len(expanded):
        base = Path(expanded)
    else:
        head = expanded[:cut]
        if not head.endswith("/"):
            return None
        base = Path(head)
    return None if base == Path("/") else base


def _canon_root_path(path: str | Path) -> Path:
    """Return realpath when resolvable, else raw ``Path``."""
    try:
        return Path(os.path.realpath(path))
    except OSError:
        return Path(path)


def default_roots(cwd: str | Path) -> list[Path]:
    """Return deduplicated canonical default roots ``(cwd, /tmp)``."""
    roots: list[Path] = []
    for default_root in (cwd, "/tmp"):
        canon = _canon_root_path(default_root)
        if canon not in roots:
            roots.append(canon)
    return roots


def _rule_root_dir(rule: Any, tool_name: str | None) -> Path | None:
    """Return resolved non-root base directory from an allow rule, else None."""
    if tool_name is not None and getattr(rule, "tool", None) not in ("*", tool_name):
        return None
    pattern = getattr(rule, "path", None)
    base = _rule_base_dir(pattern) if pattern else None
    if base is None:
        return None
    try:
        real = Path(os.path.realpath(base))
    except OSError:
        return None
    return None if real == Path("/") else real


def effective_roots(
    cwd: str | Path, policy: Any, *, tool_name: str | None = None
) -> list[Path]:
    """Union of canonical default roots plus realpaths of matching allow-rule bases.

    Takes the policy object duck-typed (``.allow`` rules with ``.tool`` /
    ``.path``) so this module never imports the policy store. When
    ``tool_name`` is provided, only ``*`` or matching-tool allow rules expand
    roots, preventing ``read`` rules from widening ``write``/``edit`` scope.
    """
    roots = default_roots(cwd)
    for rule in getattr(policy, "allow", []) or []:
        real = _rule_root_dir(rule, tool_name)
        if real is not None and real not in roots:
            roots.append(real)
    return roots


class ScopeGuard:
    """Constructor-kwarg holder for a REPL cwd (repo convention: no env sniffing)."""

    def __init__(self, cwd: str | Path) -> None:
        self.cwd = Path(cwd)

    def resolve(self, path: str | Path) -> Path:
        """Resolve ``path`` against this guard's cwd."""
        return resolve(path, self.cwd)

    def confine(self, path: str | Path, extra_roots: Iterable[str | Path] = ()) -> Path:
        """Resolve then confine ``path`` to this guard's scope plus extras."""
        return confine(path, self.cwd, extra_roots)
