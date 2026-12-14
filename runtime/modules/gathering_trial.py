"""Offline gathering module and its task settings."""
from dataclasses import dataclass
from core.catalog import ModuleSpec
from core.cooperative import Complete, ResumeAfter
from core.march_trial import MarchTrial

@dataclass
class Rehearsal:
    module_id: str
    name: str
    queue: tuple
    index: int = 0
    trial: MarchTrial | None = None

    def bind(self,trial):
        self.trial = trial
        trial.names[self.module_id] = self.name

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


def create(step, fallback, capacity, settings):
    cap=settings.get("task_limit",5)
    if type(cap) is not int or not 1 <= cap <= 5:
        raise ValueError("Invalid gathering task limit")
    queue=tuple(tuple(pair) for pair in (step.allocation or fallback))
    if not 1 <= len(queue) <= capacity <= 5:
        raise ValueError("Assign at least one march within Gathering capacity")
    if len(queue)>cap:
        raise ValueError(f"Gathering task exceeds the module limit of {cap}")
    if any(r not in ("Food","Wood","Stone","Gold") or l not in (6,7,8) for r,l in queue):
        raise ValueError("Unrecognized allocation")
    return Rehearsal(step.task_id,step.name,queue)


SPEC=ModuleSpec("gathering","Gathering",1,create)
