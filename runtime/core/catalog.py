"""Built-in workflow rehearsal modules. No external code loading."""
from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class ModuleSpec:
    key: str
    label: str
    api: int
    factory: Callable


class Catalog:
    def __init__(self, specs):
        self.entries = {}
        for spec in specs:
            if (not isinstance(spec, ModuleSpec) or not isinstance(spec.key,str)
                    or not spec.key.isidentifier() or spec.key in self.entries
                    or type(spec.api) is not int or spec.api != 1
                    or not isinstance(spec.label,str) or not spec.label.strip() or not callable(spec.factory)):
                raise ValueError("Invalid, duplicate or incompatible rehearsal module")
            self.entries[spec.key] = spec

    def create(self, step, fallback, capacity, settings):
        spec = self.entries.get(step.module_id)
        if not spec:
            raise ValueError("Unsupported module")
        module = spec.factory(step, fallback, capacity, settings.get(spec.key, {}))
        if (module.module_id != step.task_id or not callable(getattr(module,'step',None))
                or not callable(getattr(module,'bind',None))):
            raise ValueError("Invalid rehearsal module contract")
        return module


def builtins():
    from modules.gathering_trial import SPEC
    return Catalog((SPEC,))
