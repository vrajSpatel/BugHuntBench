"""Thread-safe counter, used for request ids."""

from __future__ import annotations

import threading


class Counter:
    def __init__(self, start: int = 0):
        self._value = start
        self._lock = threading.Lock()

    def increment(self, by: int = 1) -> int:
        """Add `by` and return the new value. Safe to call from many threads."""
        with self._lock:
            self._value += by
            return self._value

    @property
    def value(self) -> int:
        with self._lock:
            return self._value
