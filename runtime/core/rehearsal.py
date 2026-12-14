"""Rehearse saved workflow order and allocations. Never import gameplay actions."""
from dataclasses import dataclass
from core.cooperative import Complete, ResumeAfter
from core.module_registry import ModuleRegistry, ModuleContext
from core.workflow import run_workflow
from core.scheduler import TaskScheduler
from core.march_trial import MarchTrial


@dataclass
class Rehearsal:
    module_id: str
    name: str
    queue: tuple
    index: int = 0
    trial: MarchTrial | None = None

    def step(self, ctx):
        resource, level = self.queue[self.index]
        trial = self.trial
        requested = (resource,level)
        if trial.scenario == "Resource mismatch":
            requested = ("Stone" if resource != "Stone" else "Gold",level)
        trial.submit(ctx,self.module_id,self.index,requested,trial.sample())
        if trial.scenario == "Duplicate request":
            trial.submit(ctx,self.module_id,self.index,requested,trial.sample())
        self.index += 1
        message = f"{self.name}  /  {self.index} of {len(self.queue)}  /  {resource} L{level}"
        ctx.record("integrity", "Simulated allocation", task=self.module_id, slot=self.index,
                   resource=resource, level=level)
        ctx.report(message)
        if self.index < len(self.queue):
            return ResumeAfter(.25)
        self.index = 0
        return Complete("Plan checked")


class TrialRegistry(ModuleRegistry):
    def __init__(self):
        super().__init__()
        self.plans = {}

    def register(self,module):
        super().register(module)
        self.plans[module.module_id] = module.queue

    def bind(self, capacity, scenario):
        self.trial = MarchTrial(capacity,self.plans,scenario)
        for module in self._modules.values():
            self.trial.names[module.module_id] = module.name
            module.trial = self.trial


def prepare(workflow, fallback, capacity, scenario="Normal"):
    if workflow is None:
        raise ValueError("Save a workflow first")
    workflow.validate(("gathering",))
    registry = TrialRegistry()
    for step in workflow.steps:
        if not step.enabled:
            continue
        queue = tuple(tuple(pair) for pair in (step.allocation or fallback))
        if not 1 <= len(queue) <= capacity <= 5:
            raise ValueError("Assign at least one march within Gathering capacity")
        if any(r not in ("Food", "Wood", "Stone", "Gold") or l not in (6,7,8) for r,l in queue):
            raise ValueError("Unrecognized allocation")
        registry.register(Rehearsal(step.task_id, step.name, queue))
    registry.bind(capacity,scenario)
    return registry


def rehearse(core, workflow, registry, token, report, record):
    context = ModuleContext(token, report, record, core)
    scheduler = TaskScheduler(registry, core.input)
    return run_workflow(workflow, scheduler, context, distinct=True, begin_pass=registry.trial.begin_pass)
