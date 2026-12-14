"""Shared lifecycle for serial modules. Legacy callers may still request text."""
from dataclasses import dataclass, field, replace
from enum import StrEnum
from threading import Event, Lock
from typing import Callable, Protocol


class State(StrEnum):
    READY = 'ready'
    RUNNING = 'running'
    PAUSED = 'paused'
    SUCCEEDED = 'succeeded'
    STOPPED = 'stopped'
    FAILED = 'failed'
    CANCELLED = 'cancelled'


@dataclass(frozen=True)
class ModuleResult:
    state: State
    message: str

    def __post_init__(self):
        if not isinstance(self.state, State) or self.state in (State.READY, State.RUNNING, State.PAUSED):
            raise ValueError('Expected a terminal module state')
        if not isinstance(self.message, str):
            raise TypeError('Expected a text message')

    @classmethod
    def from_legacy(cls, value):
        if isinstance(value, cls):
            return value
        if value == 'Cancelled':
            return CANCELLED
        if isinstance(value, str) and (value.startswith('Wake observation: ') or
                                      value == 'Deployment/resume complete'):
            return cls(State.SUCCEEDED, value)
        return cls(State.STOPPED, str(value))


CANCELLED = ModuleResult(State.CANCELLED, 'Cancelled')


@dataclass(frozen=True)
class ModuleContext:
    cancel: Event
    report: Callable
    record: Callable
    services: object = None
    pause: Event = field(default_factory=Event)
    transition: Callable = field(default=lambda state: None, repr=False)

    def checkpoint(self):
        """Call between safe units of work. False means stop immediately."""
        if self.cancel.is_set():
            return False
        if self.pause.is_set():
            self.transition(State.PAUSED)
            self.report('Paused at checkpoint')
            while self.pause.is_set():
                if self.cancel.wait(.1):
                    return False
            if self.cancel.is_set():
                return False
            self.transition(State.RUNNING)
            self.report('Resumed')
        return not self.cancel.is_set()


class TaskModule(Protocol):
    module_id: str
    def run(self, context: ModuleContext) -> ModuleResult | str: ...


class ModuleRegistry:
    def __init__(self):
        self._modules = {}
        self._states = {}
        self._execution = Lock()

    def register(self, module: TaskModule):
        key = getattr(module, 'module_id', None)
        if not isinstance(key, str) or not key.strip() or key in self._modules:
            raise ValueError('Empty or duplicate module ID')
        if not any(callable(getattr(module, name, None)) for name in ('run','step')):
            raise TypeError('Module must implement run(context) or step(context)')
        self._modules[key] = module
        self._states[key] = State.READY

    def finalize(self, cancelled=False):
        """Retire unfinished tasks, preserving terminal evidence for the session."""
        if not self._execution.acquire(blocking=False):
            raise RuntimeError("Cannot finalize a running module")
        try:
            for key,state in self._states.items():
                if state in (State.READY,State.PAUSED,State.RUNNING):
                    self._states[key] = State.CANCELLED if cancelled else State.STOPPED
            return {key:state.value for key,state in self._states.items()}
        finally:
            self._execution.release()

    def ids(self):
        return tuple(self._modules)

    def state(self, module_id):
        return self._states[module_id]

    def execute(self, module_id, context):
        return self.execute_result(module_id, context).message

    def execute_result(self, module_id, context):
        if not callable(getattr(self._modules[module_id], 'run', None)):
            raise TypeError('Resumable modules require TaskScheduler')
        return self.execute_turn(module_id, context)

    def execute_turn(self, module_id, context):
        from .cooperative import Complete, ResumeAfter
        module = self._modules[module_id]
        from .integrity import Integrity
        gate = getattr(context.services, 'integrity', None)
        if isinstance(gate, Integrity):
            gate.check(context.cancel, module_id, 'turn')
        if not self._execution.acquire(blocking=False):
            raise RuntimeError('Another module is running')

        def transition(state):
            self._states[module_id] = state
            context.transition(state)
            context.record('module', 'Module state', module_id=module_id, state=state.value)

        try:
            if context.cancel.is_set():
                transition(State.CANCELLED)
                return CANCELLED
            transition(State.RUNNING)
            context.record('module', 'Module started', module_id=module_id)
            active = replace(context, transition=transition)
            result = CANCELLED
            if active.checkpoint():
                if callable(getattr(module, 'run', None)):
                    result = ModuleResult.from_legacy(module.run(active))
                else:
                    step = module.step(active)
                    if isinstance(step, ResumeAfter):
                        if not context.cancel.is_set():
                            transition(State.READY)
                            return step
                    elif isinstance(step, Complete):
                        result = ModuleResult(State.SUCCEEDED, step.outcome)
                    elif isinstance(step, ModuleResult):
                        result = step
                    else:
                        raise TypeError('Invalid step outcome')
            if context.cancel.is_set():
                result = CANCELLED
            transition(result.state)
            context.record('module', 'Module ended', module_id=module_id, outcome=result.message)
            return result
        except Exception as exc:
            self._states[module_id] = State.FAILED
            context.record('module', 'Module failed', module_id=module_id, error=str(exc))
            raise
        finally:
            self._execution.release()
