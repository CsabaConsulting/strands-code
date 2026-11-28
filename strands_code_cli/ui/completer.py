"""Slash and inline @file fuzzy completers (SKILL-01, SKILL-03, TOOL-05)."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable

from prompt_toolkit.completion import (
    Completer,
    Completion,
    DynamicCompleter,
    FuzzyCompleter,
    merge_completers,
)
from prompt_toolkit.document import Document

from strands_code_cli.platform_io import has_unsafe_chars

WordList = list[tuple[str, str]]
"""``(bare, display)`` pairs: bare names match, display text completes."""

_AT_QUERY_RE = re.compile(r'(?:^|[\s(\[\'"])@(?:"([^"\r\n]*)|([^\s"\']*))$')


def _is_subsequence(needle: str, haystack: str) -> bool:
    pos = 0
    for ch in haystack:
        if pos < len(needle) and ch == needle[pos]:
            pos += 1
    return pos == len(needle)


class SlashCompleter(Completer):
    """Complete ``/<name>`` slashes from a refreshable word callable.

    Fires only while the line is a bare slash head (starts with ``/``,
    no space yet). A ``/<namespace>:`` prefix dynamically filters live
    entries whose display begins with ``/<namespace>:`` so ``/local:``
    matches local skills and ``/<marketplace>:`` matches that catalog's
    skills without hardcoding namespaces. Unknown namespaces offer nothing.
    """

    def __init__(self, get_words: Callable[[], WordList]) -> None:
        self._get_words = get_words

    def get_completions(
        self, document: Document, complete_event
    ) -> Iterable[Completion]:
        text = document.text_before_cursor
        if not text.startswith("/") or " " in text:
            return
        query = text[1:]
        prefix: str | None = None
        if ":" in query:
            head, _, tail = query.partition(":")
            prefix = f"/{head}:"
            query = tail
        for bare, display in self._get_words():
            if prefix is not None and not display.startswith(prefix):
                continue
            if bare.startswith(query):
                yield Completion(display, start_position=-len(text))


def _at_query_span(before: str) -> tuple[str, int] | None:
    """Extract active ``@path`` query substring and replacement offset, else None."""
    if before.startswith("/") and " " not in before:
        return None
    match = _AT_QUERY_RE.search(before)
    if match is None:
        return None
    quoted, bare = match.group(1), match.group(2)
    if quoted is not None:
        return (quoted, -(len(quoted) + 2))
    query = bare or ""
    return (query, -(len(query) + 1))


def _is_safe_at_candidate(path: str, lowered_q: str) -> bool:
    """Return True when ``path`` is free of quotes/controls and matches ``lowered_q``."""
    if has_unsafe_chars(
        path, allow_whitespace=True, allow_newlines=False, forbid_chars='"'
    ):
        return False
    return not lowered_q or _is_subsequence(lowered_q, path.lower())


class AtFileCompleter(Completer):
    """Complete inline ``@<path>`` tokens from a refreshable workspace file callable."""

    def __init__(self, get_files: Callable[[], list[str]]) -> None:
        self._get_files = get_files

    def get_completions(
        self, document: Document, complete_event
    ) -> Iterable[Completion]:
        span = _at_query_span(document.text_before_cursor)
        if span is None:
            return
        query, start_pos = span
        lowered_q = query.lower()
        for path in self._get_files():
            if not _is_safe_at_candidate(path, lowered_q):
                continue
            display = f'@"{path}"' if any(c.isspace() for c in path) else f"@{path}"
            yield Completion(display, start_position=start_pos)


def build_completer(
    get_words: Callable[[], WordList],
    get_files: Callable[[], list[str]] | None = None,
) -> DynamicCompleter:
    """Fuzzy completer rebuilt from live slash words and optional @file candidates."""
    if get_files is None:
        return DynamicCompleter(lambda: FuzzyCompleter(SlashCompleter(get_words)))
    return DynamicCompleter(
        lambda: FuzzyCompleter(
            merge_completers([SlashCompleter(get_words), AtFileCompleter(get_files)])
        )
    )
