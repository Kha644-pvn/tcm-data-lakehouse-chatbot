"""Bounded process-local storage for conversation sessions."""
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass, field
from secrets import token_urlsafe
from threading import Lock
from time import monotonic

from rag.session_dialogue import Dialogue

SESSION_TOKEN_PATTERN = r"^[A-Za-z0-9_-]{32}$"


class SessionExpired(Exception):
    pass


class SessionBusy(Exception):
    pass


class SessionCapacity(Exception):
    pass


@dataclass
class _Session:
    expires_at: float
    dialogue: Dialogue = field(default_factory=Dialogue)
    busy: bool = False


class SessionStore:
    def __init__(self, *, capacity=256, ttl=3600, clock=monotonic):
        self._capacity = capacity
        self._ttl = ttl
        self._clock = clock
        self._lock = Lock()
        self._sessions: OrderedDict[str, _Session] = OrderedDict()

    def create(self):
        with self._lock:
            now = self._clock()
            for token, session in list(self._sessions.items()):
                if session.expires_at <= now and not session.busy:
                    del self._sessions[token]
            if len(self._sessions) >= self._capacity:
                oldest_idle = next((key for key, value in self._sessions.items() if not value.busy), None)
                if oldest_idle is None:
                    raise SessionCapacity()
                del self._sessions[oldest_idle]
            token = token_urlsafe(24)
            self._sessions[token] = _Session(now + self._ttl)
            return token

    @contextmanager
    def use(self, token: str):
        with self._lock:
            session = self._sessions.get(token)
            if session is None:
                raise SessionExpired()
            if session.busy:
                raise SessionBusy()
            if session.expires_at <= self._clock():
                del self._sessions[token]
                raise SessionExpired()
            session.busy = True
        try:
            yield session.dialogue
        finally:
            with self._lock:
                # A concurrent clear can detach this session without reviving it.
                if self._sessions.get(token) is session:
                    session.expires_at = self._clock() + self._ttl
                    session.busy = False
                    self._sessions.move_to_end(token)

    def clear(self, token: str):
        with self._lock:
            self._sessions.pop(token, None)
