"""Краткосрочная память: последние реплики текущей сессии (в оперативной памяти)."""
import time
from collections import deque


class History:
    def __init__(self, turns: int = 6, ttl: float = 1800.0, max_sessions: int = 200, clock=time.monotonic):
        self.turns, self.ttl, self.max_sessions, self._clock = turns, ttl, max_sessions, clock
        self._data: dict[str, tuple[deque, float]] = {}

    def _purge(self) -> None:
        now = self._clock()
        for k in [k for k, (_, ts) in self._data.items() if now - ts > self.ttl]:
            self._data.pop(k, None)
        while len(self._data) > self.max_sessions:
            self._data.pop(next(iter(self._data)), None)

    def get(self, key: str) -> list[tuple[str, str]]:
        self._purge()
        item = self._data.get(key)
        return list(item[0]) if item else []

    def add(self, key: str, user: str, assistant: str) -> None:
        self._purge()
        dq = self._data.get(key, (deque(maxlen=self.turns * 2), 0))[0]
        dq.append(("user", user[:500]))
        dq.append(("assistant", assistant[:500]))
        self._data[key] = (dq, self._clock())
