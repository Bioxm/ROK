"""Shared, fail-closed authorization for offline workflow rehearsals."""
from collections import deque
from dataclasses import dataclass
from threading import Event, RLock, Timer
from time import monotonic


@dataclass(frozen=True)
class Limits:
    seconds: int = 300
    actions: int = 50
    per_minute: int = 30

    def __post_init__(self):
        for value, maximum in zip((self.seconds, self.actions, self.per_minute), (7200, 10000, 600)):
            if type(value) is not int or not 1 <= value <= maximum:
                raise ValueError("Invalid integrity limit")


class Blocked(RuntimeError):
    pass


class Integrity:
    """One active generation per core. A stop permanently retires its token."""
    def __init__(self, owner, clock=monotonic):
        self.owner = owner
        self.clock = clock
        self.lock = RLock()
        self.current = None
        self.timer = None
        self.reason = "Idle"
        self.accepted = self.rejected = 0
        self.review = None

    def suspend(self, token, reason):
        with self.lock:
            if token is None or token is not self.current:
                raise Blocked("Inactive session")
            self.review = reason
            self.rejected += 1
            self.stop(token,reason)

    def acknowledge(self):
        with self.lock:
            if self.current is not None or self.owner._lock.locked():
                raise Blocked("Wait for the session to end")
            self.review = None
            self.reason = "Reviewed - ready for a new check"

    def begin(self, limits, modules):
        names = frozenset(modules)
        if not isinstance(limits, Limits) or not names or not all(isinstance(n,str) and n for n in names):
            raise ValueError("Invalid session")
        with self.lock:
            if self.review:
                raise Blocked("Manual review required - " + self.review)
            if self.current is not None or self.owner._lock.locked():
                raise Blocked("Input already reserved")
            self.limits, self.modules = limits, names
            self.accepted = self.rejected = 0
            self.reason = "Running"
            self.history = deque()
            self.deadline = self.clock() + limits.seconds
            token = self.current = Event()
            self.timer = Timer(limits.seconds, self.stop, (token, "Session limit reached"))
            self.timer.daemon = True
            self.timer.start()
            return token

    def stop(self, token, reason="Stopped"):
        with self.lock:
            if token is None or token is not self.current:
                return
            self.current = None
            self.reason = reason
            token.set()
            self.timer.cancel()

    def check(self, token, module, action):
        with self.lock:
            if token is None or token is not self.current:
                raise Blocked("Inactive session")
            now = self.clock()
            reason = None
            if token.is_set():
                reason = "Cancelled"
            elif now >= self.deadline:
                reason = "Session limit reached"
            elif not self.owner.held_here():
                reason = "Missing input ownership"
            elif module not in self.modules:
                reason = "Unregistered task"
            elif action not in ("turn", "simulate_march"):
                reason = "Live input locked"
            elif action == "simulate_march":
                while self.history and self.history[0] <= now - 60:
                    self.history.popleft()
                if self.accepted >= self.limits.actions:
                    reason = "Session action limit reached"
                elif len(self.history) >= self.limits.per_minute:
                    reason = "Minute limit reached"
                else:
                    self.history.append(now)
                    self.accepted += 1
            if reason:
                self.rejected += 1
                self.stop(token, reason)
                raise Blocked(reason)


def authorize_turn(owner, context, module):
    policy = getattr(owner, "integrity", None)
    if policy is not None:
        if getattr(context.services, "integrity", None) is not policy:
            raise Blocked("Wrong scheduler context")
        policy.check(context.cancel, module, "turn")


def deny_native():
    raise Blocked("Live client interaction is disabled in Alpha 8.3.9")


def offline_locked(method):
    from functools import wraps
    @wraps(method)
    def blocked(*args, **kwargs):
        deny_native()
    return blocked
