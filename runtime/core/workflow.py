"""Versioned workflow profiles; no game actions during loading."""
from dataclasses import dataclass, asdict, field, replace
from pathlib import Path
import json, os, tempfile, uuid
from core.scheduler import ScheduledTask, validate_graph
from core.module_registry import State

@dataclass(frozen=True)
class WorkflowStep:
    module_id: str
    enabled: bool = True
    delay: int = 0
    name: str = "Gathering"
    task_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    allocation: tuple = ()
    priority: int = 0
    after: str = ""

    def duplicate(self):
        return replace(self, task_id=uuid.uuid4().hex, name=self.name+" copy")

    def __post_init__(self):
        object.__setattr__(self, "allocation", tuple(tuple(r) for r in self.allocation))

@dataclass(frozen=True)
class Workflow:
    steps: tuple = field(default_factory=lambda: (WorkflowStep('gathering'),))
    repeat: int = 1
    ready_order: bool = False

    def validate(self, available):
        if type(self.repeat) is not int or not 1 <= self.repeat <= 100: raise ValueError('Repeat must be 1–100')
        if not self.steps or len(self.steps)>100: raise ValueError('Invalid step count')
        if len({s.task_id for s in self.steps}) != len(self.steps): raise ValueError('Duplicate task ID')
        if type(self.ready_order) is not bool:
            raise ValueError('Invalid scheduling mode')
        for s in self.steps:
            if type(s.priority) is not int or not 0 <= s.priority <= 100 or not isinstance(s.after,str):
                raise ValueError('Invalid scheduling settings')
            if not isinstance(s.name,str) or not s.name.strip() or len(s.name)>100 or not isinstance(s.task_id,str) or not s.task_id: raise ValueError('Invalid task identity')
            if len(s.allocation)>5 or any(len(r)!=2 or r[0] not in ('Food','Wood','Stone','Gold') or type(r[1]) is not int or r[1] not in (6,7,8) for r in s.allocation): raise ValueError('Invalid task allocation')
            if s.module_id not in available: raise ValueError('Unknown module: '+s.module_id)
            if type(s.enabled) is not bool or type(s.delay) is not int or not 0<=s.delay<=3600: raise ValueError('Invalid step settings')
        if not any(s.enabled for s in self.steps): raise ValueError('Enable at least one task')
        validate_graph(self.tasks())
        return self

    def tasks(self, distinct=False):
        tasks = []
        for s in self.steps:
            if not s.enabled:
                continue
            if self.ready_order:
                deps = (s.after,) if s.after else ()
            else:
                deps = (tasks[-1].key,) if tasks else ()
            tasks.append(ScheduledTask(s.task_id if distinct else s.module_id,
                                       s.priority, s.delay, deps, s.task_id))
        return tasks

class WorkflowStore:
    def __init__(self,path): self.path=Path(path)
    def load(self):
        if not self.path.exists(): return Workflow()
        return self.decode(json.loads(self.path.read_text(encoding='utf-8-sig')))

    @staticmethod
    def decode(data):
        if data['version'] not in (1,2,3): raise ValueError('Unsupported workflow version')
        return Workflow(tuple(WorkflowStep(**s) for s in data['steps']),data['repeat'], data.get('ready_order',False))
    def save(self,workflow,available, *, global_slots=None):
        workflow.validate(available)
        payload = dict(version=3, **asdict(workflow))
        if global_slots is not None:
            payload["global_slots"] = global_slots
        self.path.parent.mkdir(parents=True,exist_ok=True)
        fd,tmp=tempfile.mkstemp(dir=self.path.parent)
        try:
            with os.fdopen(fd,'w',encoding='utf-8') as f: json.dump(payload,f,indent=2)
            os.replace(tmp,self.path)
        finally:
            if os.path.exists(tmp): os.unlink(tmp)

def run_workflow(workflow,scheduler,context,distinct=False,between_passes=None,begin_pass=None):
    workflow.validate(tuple(s.module_id for s in workflow.steps) if distinct else scheduler.registry.ids())
    for i in range(workflow.repeat):
        if context.cancel.is_set(): return 'Cancelled'
        if begin_pass is not None:
            begin_pass(i+1)
        context.record('workflow','Workflow pass started',number=i+1,total=workflow.repeat)
        result=scheduler.run_result(workflow.tasks(distinct),context)
        context.record('workflow','Workflow pass ended',number=i+1,outcome=result.message)
        if context.cancel.is_set(): return 'Cancelled'
        if result.state is not State.SUCCEEDED: return result.message
        if between_passes and i+1<workflow.repeat:
            with scheduler.ownership.try_claim() as acquired:
                if not acquired:raise RuntimeError('Input unavailable before break')
                if not between_passes(i+1,context):return 'Cancelled' 
    return result.message
