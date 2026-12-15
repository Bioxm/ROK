"""Named local profiles. Keep imported files outside the save destination."""
import json
import ntpath
from pathlib import Path

from PySide6.QtCore import QSettings

from core.workflow import WorkflowStore, WorkflowStep, Workflow


def profile_path(directory, name):
    name = name.strip()
    # Profiles must remain valid on Windows even when checked on a POSIX host.
    if (not name or len(name) > 100 or name.endswith(".")
            or ntpath.isreserved(name) or any(c in name for c in '/\\:')):
        raise ValueError("Enter a valid Windows workflow name (1 to 100 characters)")
    path = directory / (name + ".json")
    if path.is_symlink():
        raise ValueError("Choose a regular workflow file")
    return path


def read_profile(path):
    raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    plan = WorkflowStore.decode(raw).validate(("gathering",))
    slots = raw.get("global_slots")
    # R1 stored inheritance outside workflow.json. Only read its known sidecar.
    if slots is None and path.name == "workflow.json" and path.parent.name == "Restoration840R1":
        sidecar = path.with_name("settings.ini")
        if sidecar.is_file():
            saved = QSettings(str(sidecar), QSettings.IniFormat).value("global_slots", "")
            if saved:
                slots = json.loads(saved)
    if slots is not None:
        if not isinstance(slots, list) or not all(isinstance(pair, list) for pair in slots):
            raise ValueError("Invalid global allocation")
        step = WorkflowStep("gathering", allocation=slots)
        Workflow((step,)).validate(("gathering",))
        slots = step.allocation
    return plan, slots
