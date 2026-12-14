"""Opt-in, single-worker scheduling for short, resumable module steps."""
from collections import deque
from dataclasses import dataclass
from math import isfinite
from threading import Lock
from time import monotonic
from typing import Protocol
from .module_registry import ModuleContext


@dataclass(frozen=True)
class ResumeAfter:
    seconds: float

    def __post_init__(self):
        if not isfinite(self.seconds) or self.seconds < 0:
            raise ValueError('Invalid resume delay')


@dataclass(frozen=True)
class Complete:
    outcome: str


class StepModule(Protocol):
    module_id: str
    def step(self, context: ModuleContext) -> ResumeAfter | Complete: ...


class CooperativeScheduler:
    """Each instance owns one queue. Share CoreServices.input with serial tasks."""
    def __init__(self, ownership, clock=monotonic):
        self.ownership = ownership
        self.clock = clock
        self.lock = Lock()

    def run(self, modules, context):
        if not self.lock.acquire(False):
            raise RuntimeError('Scheduler already running')
        try:
            return self._run(tuple(modules), context)
        finally:
            self.lock.release()

    def _run(self, modules, context):
        ids = {m.module_id for m in modules}
        if len(ids) != len(modules) or not all(ids):
            raise ValueError('Missing or duplicate module ID')
        queue = deque((self.clock(), m) for m in modules)
        outcomes = {}
        while queue:
            if context.cancel.is_set():
                return 'Cancelled'
            now = self.clock()
            for _ in range(len(queue)):
                due, module = queue.popleft()
                if due <= now:
                    break
                queue.append((due, module))
            else:
                timeout = min(item[0] for item in queue) - now
                if context.cancel.wait(timeout):
                    return 'Cancelled'
                continue
            with self.ownership.claim():
                if context.cancel.is_set():
                    return 'Cancelled'
                from .integrity import authorize_turn
                authorize_turn(self.ownership, context, module.module_id)
                result = module.step(context)
            if context.cancel.is_set():
                return 'Cancelled'
            if isinstance(result, ResumeAfter):
                queue.append((self.clock() + result.seconds, module))
                context.record('scheduler', 'Step yielded', module_id=module.module_id,
                               duration=result.seconds)
            elif isinstance(result, Complete):
                outcomes[module.module_id] = result.outcome
                context.record('scheduler', 'Step completed', module_id=module.module_id,
                               outcome=result.outcome)
            else:
                raise TypeError('Expected ResumeAfter or Complete')
        return outcomes
