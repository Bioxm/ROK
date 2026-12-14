"""Window-scoped march inventory. Only complete observations authorize dispatch."""
from contextlib import contextmanager
from dataclasses import dataclass
from time import monotonic
from threading import RLock, get_ident
from march_memory import MarchMemory, SessionMemory


@dataclass(frozen=True)
class Snapshot:
    capacity: int | None
    rows: tuple
    reserved: int
    verified: bool
    observed_at: float = 0.0

    @property
    def available(self):
        if self.capacity is None or not self.verified:
            return None
        return self.capacity - len(self.rows) - self.reserved


class Roster(MarchMemory):
    def __init__(self, path=None):
        super().__init__(path)
        self._lock = RLock()
        self._observed_at = 0.0
        self._capacity = None
        self._verified = False
        self._closed = False
        self._lease = None
        self._owners = {}

    def snapshot(self):
        with self._lock:
            rows = tuple(dict(row, owner=self._owners.get(key)) for key,row in self.records.items())
            pending = self._lease['remaining'] if self._lease else 0
            return Snapshot(self._capacity, rows, pending, self._verified, self._observed_at)

    def invalidate(self):
        with self._lock:
            self._closed = True
            self._verified = False
            self._owners.clear()

    def require_scan(self):
        with self._lock:
            self._verified = False

    def observe(self, rows, expected, capacity):
        with self._lock:
            if self._lease and self._lease['thread'] != get_ident():
                raise RuntimeError('Observation conflicts with active dispatch')
            self._verified = False
            if self._closed:
                raise RuntimeError('Window session expired')
            if type(capacity) is not int or not 1 <= capacity <= 5:
                raise ValueError('Invalid march capacity')
            if type(expected) is not int or not 0 <= expected <= capacity:
                raise ValueError('Invalid deployed count')
            lease = self._lease
            if lease and (capacity != self._capacity or not len(self.records) <= expected <= len(self.records)+lease['remaining']):
                raise RuntimeError('Unexpected capacity change during dispatch')
            previous = self.records
            rows = super().update(rows, expected)
            # Attribution is stricter than OCR resource recovery. Never infer a
            # task from row order, a fuzzy name, or a saved session.
            owners = {}
            for key, row in self.records.items():
                old = previous.get(key)
                if old and key in self._owners:
                    if old['status']=='retreating' and row['status']!='retreating':
                        continue
                    if old['status']=='gathering' and row['status']=='marching to gather':
                        continue
                    if any(old.get(k) and row.get(k) and old[k]!=row[k] for k in ('resource','level')):
                        continue
                    owners[key] = self._owners[key]
            if lease:
                added = self.records.keys() - previous.keys()
                if previous.keys() <= self.records.keys():
                    for key in added:
                        row = self.records[key]
                        if row['status'] in ('gathering','marching to gather') and row.get('resource') and row.get('level'):
                            owners[key] = lease['owner']
                lease['remaining'] -= expected-len(previous)
            self._owners = owners
            self._capacity = capacity
            self._observed_at = monotonic()
            self._verified = True
            return rows

    def update(self, rows, expected):
        return self.observe(rows, expected, self._capacity)

    @contextmanager
    def reserve(self, owner, amount, occupied):
        with self._lock:
            if not isinstance(owner,str) or not owner.strip() or type(amount) is not int or amount < 1:
                raise ValueError('Invalid reservation')
            if self._lease:
                raise RuntimeError('Another dispatch is active')
            if not self._verified or self._closed or occupied != len(self.records):
                raise RuntimeError('Fresh march scan required')
            if amount > self._capacity - occupied:
                raise RuntimeError('Insufficient march capacity')
            self._lease = dict(owner=owner, remaining=amount, thread=get_ident())
        successful = False
        try:
            yield
            with self._lock:
                successful = self._verified and not self._lease['remaining']
        finally:
            with self._lock:
                self._lease = None
                if not successful:
                    self._verified = False


class MarchManager(SessionMemory):
    """One active game session. Changing windows retires old references."""
    def __init__(self, path=None):
        self.path = path
        self._lock = RLock()
        self.window = None
        self.memory = Roster(path)

    def for_window(self, window):
        with self._lock:
            return super().for_window(window)

    def invalidate(self):
        with self._lock:
            self.memory.invalidate()
            self.memory = Roster(self.path)
            self.window = None

    def snapshot(self, window):
        with self._lock:
            if self.window == window:
                return self.memory.snapshot()
            return None
