"""Reentrant stdin guard: single-reader synchronization leaf for interactive UI prompts."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager


class StdinGuard(threading.Event):
    """Reentrant stdin guard: the single-reader invariant for dialogs.

    ``threading.Event``-compatible — ``set()`` acquires one hold,
    ``clear()`` releases one hold, ``held()``/``is_set()`` report
    whether any hold is outstanding — and refcounted so overlapping
    dialogs keep steering readers parked until the last holder releases.
    """

    def __init__(self) -> None:
        super().__init__()
        self._guard_lock = threading.Lock()
        self._holders = 0

    def set(self) -> None:
        """Acquire one hold (parking is idempotent, release counted)."""
        with self._guard_lock:
            self._holders += 1
            super().set()

    def clear(self) -> None:
        """Release one hold; a stray clear without a hold still clears."""
        with self._guard_lock:
            if self._holders > 0:
                self._holders -= 1
            if self._holders == 0:
                super().clear()

    def held(self) -> bool:
        """True while any dialog holds the guard (readers poll this)."""
        return self.is_set()

    @contextmanager
    def hold(self) -> Iterator[None]:
        """Hold the guard for the block; release even on error."""
        self.set()
        try:
            yield
        finally:
            self.clear()


stdin_guard = StdinGuard()
"""Session stdin guard: held while any mid-turn prompt reads from stdin."""
