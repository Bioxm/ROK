"""Synthetic game events. No client handles, saved march files or device calls."""
from dataclasses import dataclass
from time import monotonic
from .integrity import Blocked
from .march_manager import Roster

SCENARIOS = (
    "Normal", "Duplicate request", "Stale roster", "Resource mismatch",
    "Verification request", "Connection lost", "Unconfirmed march", "Unknown screen",
)


@dataclass(frozen=True)
class Observation:
    rows: tuple
    capacity: int
    at: float
    state: str = "ready"


class MarchTrial:
    """One simulated roster shared by all tasks in a pass, reset on a new pass."""
    def __init__(self, capacity, plans, scenario="Normal", clock=monotonic):
        if scenario not in SCENARIOS or type(capacity) is not int or not 1 <= capacity <= 5:
            raise ValueError("Invalid rehearsal settings")
        self.capacity = capacity
        self.plans = {key: tuple(queue) for key,queue in plans.items()}
        self.scenario = scenario
        self.clock = clock
        self.number = 0
        self.rows = {}
        self.pending = set()
        self.confirmed = 0
        self.failure = None
        self.names = {}

    def begin_pass(self, number):
        if number != self.number + 1:
            raise Blocked("Invalid workflow pass")
        self.number = number
        self.roster = Roster()
        self.rows = {}
        self.pending = set()

    def sample(self):
        # The offline fixture produces a fresh, complete observation per turn.
        state = self.scenario if self.scenario in (
            "Verification request","Connection lost","Unknown screen") else "ready"
        return Observation(tuple(dict(r) for r in self.rows.values()),self.capacity,
                           self.clock() - (10 if self.scenario == "Stale roster" else 0),state)

    def submit(self, ctx, task, slot, pair, observation):
        gate = ctx.services.integrity
        with gate.lock:
            gate.check(ctx.cancel,task,"turn")
            key = (self.number,task,slot)
            def event(reason):
                ctx.record("integrity",reason,workflow_pass=self.number,task=task,
                           slot=slot+1,scenario=self.scenario,confirmed=self.confirmed,
                           capacity=self.capacity,occupied=len(self.rows),pending=len(self.pending),
                           requested=pair, state=observation.state)
            def hold(reason):
                self.failure = task, slot+1
                self.roster.require_scan()
                gate.suspend(ctx.cancel,reason)
                event(reason)
                raise Blocked(reason)
            if observation.state != "ready":
                hold(observation.state if observation.state in (
                    "Verification request","Connection lost") else "Unknown screen")
            if not 0 <= self.clock()-observation.at <= 2:
                hold("Stale roster")
            if key in self.pending or key in self.rows:
                hold("Duplicate request")
            if self.pending:
                hold("Unconfirmed march")
            queue = self.plans.get(task,())
            if type(slot) is not int or not 0 <= slot < len(queue) or pair != queue[slot]:
                hold("Resource mismatch")
            if observation.capacity != self.capacity or len(observation.rows) != len(self.rows):
                hold("Roster count changed")
            def signature(r):
                return tuple(r.get(k) for k in ("identity","units","status","resource","level"))
            if {signature(row) for row in observation.rows} != {signature(row) for row in self.rows.values()}:
                hold("Roster identity or assignment changed")
            self.roster.observe(observation.rows,len(self.rows),self.capacity)
            if self.roster.snapshot().available < 1:
                hold("March capacity exhausted")
            with self.roster.reserve(task,1,len(self.rows)):
                gate.check(ctx.cancel,task,"simulate_march")
                self.pending.add(key)
                event("March reserved")
                if self.scenario == "Unconfirmed march":
                    hold("Unconfirmed march")
                row = dict(identity=f"Simulated {len(self.rows)+1}",units=1,
                           status="gathering",resource=pair[0],level=pair[1])
                self.roster.observe([*self.rows.values(),row],len(self.rows)+1,self.capacity)
                self.rows[key] = row
                self.pending.remove(key)
                self.confirmed += 1
                event("March confirmed")
