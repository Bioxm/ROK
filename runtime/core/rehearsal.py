"""Rehearse saved workflow order and allocations. Never import gameplay actions."""
from core.catalog import builtins
from core.module_registry import ModuleRegistry, ModuleContext, State
from core.workflow import run_workflow
from core.scheduler import TaskScheduler
from core.march_trial import MarchTrial


class TrialRegistry(ModuleRegistry):
    def __init__(self):
        super().__init__()
        self.plans = {}
        self.labels = {}

    def register(self,module):
        super().register(module)
        self.plans[module.module_id] = module.queue

    def begin_pass(self, number):
        self.trial.begin_pass(number)
        for key in self.ids():
            self._states[key] = State.READY

    def bind(self, capacity, scenario):
        self.trial = MarchTrial(capacity,self.plans,scenario)
        for module in self._modules.values():
            module.bind(self.trial)


def prepare(workflow, fallback, capacity, scenario="Normal", *, settings=None, catalog=None):
    if workflow is None:
        raise ValueError("Save a workflow first")
    catalog = catalog or builtins()
    workflow.validate(tuple(catalog.entries))
    registry = TrialRegistry()
    for step in workflow.steps:
        if not step.enabled:
            continue
        registry.labels[step.task_id]=catalog.entries[step.module_id].label
        registry.register(catalog.create(step, fallback, capacity, settings or {}))
    registry.bind(capacity,scenario)
    return registry


def rehearse(core, workflow, registry, token, report, record):
    context = ModuleContext(token, report, record, core)
    scheduler = TaskScheduler(registry, core.input)
    return run_workflow(workflow, scheduler, context, distinct=True, begin_pass=registry.begin_pass)
