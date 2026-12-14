"""One worker, dependency-aware scheduling and interruptible waits."""
from dataclasses import dataclass
from threading import Lock
from time import monotonic, time
from math import isfinite
from .module_registry import CANCELLED, ModuleResult, State
from .cooperative import ResumeAfter


@dataclass(frozen=True)
class ScheduledTask:
    module_id: str
    priority: int = 0
    delay: float = 0
    prerequisites: tuple = ()
    task_id: str = ''
    marches: int = 0
    window: object = None

    @property
    def key(self):
        return self.task_id or self.module_id


def validate_graph(tasks):
    graph = {t.key: set(t.prerequisites) for t in tasks}
    if len(graph) != len(tasks):
        raise ValueError('Duplicate scheduler task ID')
    for key, deps in graph.items():
        if deps - graph.keys():
            raise RuntimeError('Unmet task prerequisites: '+key)
    done = set()
    while graph:
        ready = {key for key, deps in graph.items() if deps <= done}
        if not ready:
            raise ValueError('Circular task dependencies')
        done.update(ready)
        for key in ready:
            del graph[key]


class TaskScheduler:
    def __init__(self, registry, ownership, clock=monotonic, resource_timeout=30, mouse_wait=None, breaks=None):
        self.breaks=breaks
        self.mouse_wait=mouse_wait
        if not isfinite(resource_timeout) or resource_timeout <= 0:
            raise ValueError('Invalid resource timeout')
        self.registry = registry
        self.ownership = ownership
        self.clock = clock
        self.resource_timeout = resource_timeout
        self._lock = Lock()

    def run(self, tasks, context):
        return self.run_result(tasks, context).message

    def run_result(self, tasks, context):
        if not self._lock.acquire(blocking=False):
            raise RuntimeError('Scheduler already running')
        try:
            return self._dispatch(list(tasks), context)
        finally:
            self._lock.release()

    def _dispatch(self, queue, ctx):
        for t in queue:
            if t.module_id not in self.registry.ids():
                raise ValueError('Unknown module: '+t.module_id)
            if not isfinite(t.delay) or t.delay < 0:
                raise ValueError('Invalid task delay')
            if type(t.priority) is not int or type(t.marches) is not int or not 0 <= t.marches <= 5:
                raise ValueError('Invalid task requirements')
            if t.marches and (t.window is None or not getattr(ctx.services, 'marches', None)):
                raise ValueError('March requests require a window and shared services')
        validate_graph(queue)
        for task in queue:
            ctx.record('scheduler','Task queued',module_id=task.module_id,
                       task_id=task.key,priority=task.priority)
        done, due, blocked = {}, {}, {}
        started = self.clock()
        result = ModuleResult(State.STOPPED, 'No tasks queued')
        input_since = None
        while queue:
            if not ctx.checkpoint():
                return CANCELLED
            now = self.clock()
            ready, waits = [], []
            for t in queue:
                if not done.keys() >= set(t.prerequisites):
                    continue
                if t.key not in due:
                    due[t.key] = max((done[k] for k in t.prerequisites), default=started)+t.delay
                if due[t.key] > now:
                    waits.append(due[t.key]-now)
                    continue
                reason = None
                if t.marches:
                    snap = ctx.services.marches.snapshot(t.window)
                    if snap is None or snap.available is None or snap.reserved or snap.available < t.marches:
                        reason = 'verified march capacity'
                if reason:
                    if t.key not in blocked:
                        blocked[t.key] = now
                        ctx.record('scheduler','Waiting for '+reason,task_id=t.key)
                    if now-blocked[t.key] >= self.resource_timeout:
                        return ModuleResult(State.STOPPED,'Timed out waiting for '+reason+' for '+t.key)
                    waits.append(.2)
                else:
                    blocked.pop(t.key,None)
                    ready.append(t)
            if not ready:
                delay = min(waits)
                if not blocked:
                    ctx.record('wait','Scheduler delay',duration=delay,completion=time()+delay)
                if self.mouse_wait and not blocked:
                    self.mouse_wait(delay)
                try:
                    if ctx.cancel.wait(delay):
                        return CANCELLED
                finally:
                    if self.mouse_wait:
                        self.mouse_wait(0)
                continue
            task = max(ready,key=lambda t:t.priority)
            with self.ownership.try_claim() as acquired:
                if acquired:
                    if ctx.cancel.is_set():
                        return CANCELLED
                    input_since = None
                    ctx.record('scheduler','Task running',module_id=task.module_id,task_id=task.key)
                    try:
                        if getattr(self.ownership, 'integrity', None) is not None and getattr(ctx.services, 'input', None) is not self.ownership:
                            raise RuntimeError('Wrong scheduler context')
                        result = self.registry.execute_turn(task.module_id,ctx)
                    except Exception as exc:
                        ctx.record('scheduler','Task failed',module_id=task.module_id,error=str(exc))
                        raise
            if not acquired:
                if input_since is None:
                    input_since = now
                    ctx.record('scheduler','Waiting for input',task_id=task.key)
                if now-input_since >= self.resource_timeout:
                    return ModuleResult(State.STOPPED,'Timed out waiting for input')
                if ctx.cancel.wait(.1):
                    return CANCELLED
                continue
            if ctx.cancel.is_set():
                return CANCELLED
            if self.breaks and self.breaks.pending and isinstance(result,ResumeAfter):
                if not self.breaks.rest(ctx):
                    return CANCELLED
            queue.remove(task)
            if isinstance(result,ResumeAfter):
                due[task.key] = self.clock()+result.seconds
                queue.append(task)
                ctx.record('scheduler','Step yielded',module_id=task.module_id,duration=result.seconds)
                continue
            ctx.record('scheduler','Task ended',module_id=task.module_id,outcome=result.message)
            if result.state is not State.SUCCEEDED:
                return result
            done[task.key] = self.clock()
        return result
