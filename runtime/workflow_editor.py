"""Graphical editor for offline gathering workflow profiles."""
from dataclasses import replace
from PySide6 import QtWidgets as W
from core.workflow import Workflow, WorkflowStep

RESOURCES = ("Food", "Wood", "Stone", "Gold")


class Allocation(W.QWidget):
    def __init__(self, parent=None, inherit=False):
        super().__init__(parent)
        layout = W.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.fields = []
        for _ in range(5):
            field = W.QComboBox()
            field.addItem("Empty", None)
            for resource in RESOURCES:
                for level in (6, 7, 8):
                    field.addItem(f"{resource} L{level}", (resource, level))
            layout.addWidget(field)
            self.fields.append(field)
        self.inherit = W.QCheckBox("Use global allocation") if inherit else None
        if self.inherit:
            layout.addWidget(self.inherit)
            self.inherit.toggled.connect(lambda checked: [x.setEnabled(not checked) for x in self.fields])

    def set_value(self, allocation):
        for index, field in enumerate(self.fields):
            value = allocation[index] if index < len(allocation) else None
            field.setCurrentIndex(next((i for i in range(field.count()) if field.itemData(i) == value), 0))
        if self.inherit:
            self.inherit.setChecked(not allocation)

    def value(self):
        if self.inherit and self.inherit.isChecked():
            return ()
        return tuple(field.currentData() for field in self.fields if field.currentData() is not None)


class WorkflowEditor(W.QWidget):
    def __init__(self):
        super().__init__()
        self.steps = []
        form = W.QVBoxLayout(self)
        form.addWidget(W.QLabel("Global allocation for tasks that inherit it"))
        self.global_slots = Allocation()
        self.global_slots.set_value((("Food", 7),))
        form.addWidget(self.global_slots)
        settings = W.QHBoxLayout()
        self.repeat = W.QSpinBox()
        self.repeat.setRange(1, 100)
        self.ready = W.QCheckBox("Run ready tasks by priority")
        settings.addWidget(W.QLabel("Passes"))
        settings.addWidget(self.repeat)
        settings.addWidget(self.ready)
        form.addLayout(settings)
        self.list = W.QListWidget()
        form.addWidget(self.list, 1)
        controls = W.QHBoxLayout()
        form.addLayout(controls)
        for label, callback in (("Add", self.add), ("Duplicate", self.duplicate),
                                ("Remove", self.remove), ("Up", lambda: self.move(-1)),
                                ("Down", lambda: self.move(1))):
            button = W.QPushButton(label)
            button.clicked.connect(callback)
            controls.addWidget(button)
        detail = W.QFormLayout()
        form.addLayout(detail)
        self.name = W.QLineEdit()
        self.enabled = W.QCheckBox()
        self.delay = W.QSpinBox()
        self.delay.setRange(0, 3600)
        self.priority = W.QSpinBox()
        self.priority.setRange(0, 100)
        self.after = W.QComboBox()
        self.slots = Allocation(inherit=True)
        for label, field in (("Task name", self.name), ("Enabled", self.enabled),
                             ("Delay (seconds)", self.delay), ("Priority", self.priority),
                             ("After task", self.after), ("Allocation", self.slots)):
            detail.addRow(label, field)
        self.active = -1
        self.list.currentRowChanged.connect(self.select)

    def store_row(self):
        if 0 <= self.active < len(self.steps):
            row = self.steps[self.active]
            self.steps[self.active] = replace(row, name=self.name.text(), enabled=self.enabled.isChecked(),
                delay=self.delay.value(), priority=self.priority.value(), after=self.after.currentData() or "",
                allocation=self.slots.value())
            self.list.item(self.active).setText(self.name.text())

    def select(self, index):
        self.store_row()
        self.active = index
        if not 0 <= index < len(self.steps):
            return
        row = self.steps[index]
        self.name.setText(row.name)
        self.enabled.setChecked(row.enabled)
        self.delay.setValue(row.delay)
        self.priority.setValue(row.priority)
        self.after.clear()
        self.after.addItem("None", "")
        for i, step in enumerate(self.steps):
            if i != index:
                self.after.addItem(step.name, step.task_id)
        if row.after and self.after.findData(row.after) < 0:
            self.after.addItem("Missing prerequisite", row.after)
        self.after.setCurrentIndex(max(0, self.after.findData(row.after)))
        self.slots.set_value(row.allocation)

    def show_steps(self, index):
        self.active = -1
        self.list.blockSignals(True)
        self.list.clear()
        self.list.addItems([step.name for step in self.steps])
        self.list.setCurrentRow(index)
        self.list.blockSignals(False)
        self.select(index)

    def load(self, plan):
        plan.validate(("gathering",))
        self.steps = list(plan.steps)
        self.repeat.setValue(plan.repeat)
        self.ready.setChecked(plan.ready_order)
        self.show_steps(0)

    def plan(self):
        self.store_row()
        return Workflow(tuple(self.steps), self.repeat.value(), self.ready.isChecked())

    def add(self):
        self.store_row()
        if len(self.steps) < 100:
            self.steps.append(WorkflowStep("gathering"))
            self.show_steps(len(self.steps)-1)

    def duplicate(self):
        self.store_row()
        if self.active >= 0 and len(self.steps) < 100:
            self.steps.insert(self.active+1, self.steps[self.active].duplicate())
            self.show_steps(self.active+1)

    def remove(self):
        self.store_row()
        if self.active >= 0 and len(self.steps)>1:
            removed = self.steps.pop(self.active)
            self.steps = [replace(s, after="") if s.after == removed.task_id else s for s in self.steps]
            self.show_steps(min(self.active, len(self.steps)-1))

    def move(self, delta):
        self.store_row()
        target = self.active + delta
        if self.active >= 0 and 0 <= target < len(self.steps):
            self.steps[target], self.steps[self.active] = self.steps[self.active], self.steps[target]
            self.show_steps(target)
