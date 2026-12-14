"""Shared, dependency-injected services; no GUI or Windows imports."""
from threading import Lock, get_ident
from core.integrity import Integrity
from contextlib import contextmanager
from core.march_manager import MarchManager

class InputOwnership:
    def __init__(self):
        self._lock = Lock()
        self._thread = None
        self.integrity = None

    def held_here(self):
        return self._thread == get_ident()

    @contextmanager
    def try_claim(self):
        acquired = self._lock.acquire(blocking=False)
        try:
            if acquired:
                self._thread = get_ident()
            yield acquired
        finally:
            if acquired:
                self._thread = None
                self._lock.release()

    @contextmanager
    def claim(self):
        if not self._lock.acquire(blocking=False):
            raise RuntimeError('Input already owned by another module')
        try:
            self._thread = get_ident()
            yield
        finally:
            self._thread = None
            self._lock.release()

class CoreServices:
    def __init__(self):
        self.input = InputOwnership()
        self.integrity = self.input.integrity = Integrity(self.input)
        self.marches = MarchManager()
