"""Midnight offline restoration. All dispatches are synthetic."""
from datetime import datetime
import json
import os
from pathlib import Path
import sys
from time import monotonic

from PySide6 import QtCore as C, QtWidgets as W
from core.integrity import Limits
from core.march_trial import SCENARIOS
from core.rehearsal import prepare, rehearse
from core.services import CoreServices
from core.workflow import Workflow, WorkflowStore
from local_records import History, Resources
from workflow_editor import WorkflowEditor


class Run(C.QThread):
    progress = C.Signal(str)

    def __init__(self, core, plan, registry, limits):
        super().__init__()
        self.core, self.plan, self.registry = core, plan, registry
        self.token = core.integrity.begin(limits, registry.ids())
        self.started = monotonic()

    def run(self):
        try:
            outcome = rehearse(self.core, self.plan, self.registry, self.token,
                                self.progress.emit, lambda *args, **kwargs: None)
            reason = "Complete" if outcome == "Plan checked" else outcome
        except Exception as exc:
            reason = str(exc)
        self.core.integrity.stop(self.token, reason)


class Midnight(W.QWidget):
    def __init__(self, folder=None):
        super().__init__()
        root = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / "RoKGathering"
        self.folder = folder if folder is not None else root / "Restoration840R1"
        self.legacy = root / "workflow.json"
        self.store = WorkflowStore(self.folder / "workflow.json")
        self.prefs = C.QSettings(str(self.folder / "settings.ini"), C.QSettings.IniFormat)
        self.history = History(self.folder / "history.jsonl")
        self.core = CoreServices()
        self.resources = Resources()
        self.job = self.replay = None
        self.setWindowTitle("Midnight | Alpha 8.4.0-R1")
        self.resize(1000, 700)
        self.setStyleSheet("QWidget{background:#101a2a;color:#e8f1ff} "
                           "QPushButton,QComboBox,QSpinBox,QLineEdit{background:#22364f;padding:6px;border:1px solid #49658b}")
        layout = W.QVBoxLayout(self)
        layout.addWidget(W.QLabel("Midnight  /  Offline rehearsal"))
        self.tabs = W.QTabWidget()
        layout.addWidget(self.tabs)
        dashboard = self.page("Dashboard")
        self.meters = W.QLabel()
        dashboard.addWidget(self.meters)
        dashboard.addWidget(self.button("Screenshot replay", self.open_replay))
        self.status = W.QLabel("Ready")
        self.status.setTextFormat(C.Qt.PlainText)
        self.status.setWordWrap(True)
        dashboard.addWidget(self.status)
        self.log = W.QPlainTextEdit(readOnly=True)
        self.log.setMaximumBlockCount(200)
        dashboard.addWidget(self.log)
        edit = self.page("Workflow")
        self.editor = WorkflowEditor()
        edit.addWidget(self.editor)
        edit.addWidget(self.button("Import saved workflow", self.import_plan))
        edit.addWidget(self.button("Save workflow", self.save))
        integrity = self.page("Integrity")
        options = W.QFormLayout()
        integrity.addLayout(options)
        self.minutes = self.limit(options, "Session minutes", 1, 120, 5)
        self.actions = self.limit(options, "Simulated marches per session", 1, 10000, 50)
        self.rate = self.limit(options, "Simulated marches per rolling minute", 1, 600, 30)
        self.capacity = self.limit(options, "Simulated roster capacity", 1, 5, 5)
        self.scenario = W.QComboBox()
        self.scenario.addItems(SCENARIOS)
        options.addRow("Simulated event", self.scenario)
        integrity.addWidget(self.button("Acknowledge and reset", self.reset))
        integrity.addStretch()
        past = self.page("History")
        self.recording = W.QCheckBox("Save local summaries")
        self.recording.setChecked(self.prefs.value("recording", True, type=bool))
        self.recording.toggled.connect(lambda value: self.prefs.setValue("recording", value))
        past.addWidget(self.recording)
        self.table = W.QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Started", "Outcome", "Seconds", "Tried", "Confirmed", "Rejected"])
        self.table.setEditTriggers(W.QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(W.QHeaderView.Stretch)
        past.addWidget(self.table)
        past.addWidget(W.QLabel("The latest 50 recorded rehearsals are kept locally."))
        self.tabs.currentChanged.connect(self.refresh_history)
        row = W.QHBoxLayout()
        layout.addLayout(row)
        self.start_button = self.button("Check workflow", self.start)
        row.addWidget(self.start_button)
        row.addWidget(self.button("Stop / Esc", self.stop))
        C.QCoreApplication.instance().installEventFilter(self)
        self.timer = C.QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(1500)
        self.editor.load(Workflow())
        try:
            if self.store.path.exists():
                self.editor.load(self.store.load())
            saved = self.prefs.value("global_slots", "")
            if saved:
                slots = tuple(tuple(pair) for pair in json.loads(saved))
                self.editor.global_slots.set_value(slots)
        except (OSError, KeyError, ValueError, TypeError) as exc:
            self.status.setText(f"Saved settings need review / {exc}")
        self.refresh()

    def page(self, name):
        page = W.QWidget()
        self.tabs.addTab(page, name)
        return W.QVBoxLayout(page)

    @staticmethod
    def button(name, callback):
        button = W.QPushButton(name)
        button.clicked.connect(callback)
        return button

    @staticmethod
    def limit(form, name, low, high, default):
        field = W.QSpinBox()
        field.setRange(low, high)
        field.setValue(default)
        form.addRow(name, field)
        return field

    def import_plan(self):
        path, _ = W.QFileDialog.getOpenFileName(self, "Import workflow profile", str(self.legacy.parent), "JSON (*.json)")
        if path:
            self.load_profile(Path(path))

    def load_profile(self, path):
        try:
            if not path.is_file():
                raise ValueError("Profile does not exist")
            self.editor.load(WorkflowStore(path).load())
            self.tabs.setCurrentIndex(1)
            self.status.setText("Imported. Check global slots for tasks that inherit them.")
            return True
        except (OSError, UnicodeError, KeyError, TypeError, ValueError, RuntimeError) as exc:
            self.status.setText(f"Import rejected / {exc}")
            self.tabs.setCurrentIndex(0)
            return False

    def save(self):
        try:
            plan = self.editor.plan()
            fallback = self.editor.global_slots.value()
            prepare(plan, fallback, self.capacity.value())
            self.store.save(plan, ("gathering",))
            self.prefs.setValue("global_slots", json.dumps(fallback))
            self.prefs.sync()
            if self.prefs.status() != C.QSettings.NoError:
                raise OSError("Global allocation could not be saved")
            self.status.setText("Workflow saved")
            return plan
        except (OSError, KeyError, TypeError, ValueError, RuntimeError) as exc:
            self.status.setText(f"Workflow rejected / {exc}")
            self.tabs.setCurrentIndex(0)
            return None

    def start(self):
        if self.job or self.core.integrity.review:
            return
        plan = self.save()
        if plan is None:
            return
        registry = prepare(plan, self.editor.global_slots.value(),
                           self.capacity.value(), self.scenario.currentText())
        limits = Limits(self.minutes.value()*60, self.actions.value(), self.rate.value())
        self.job = Run(self.core, plan, registry, limits)
        self.job.progress.connect(self.log.appendPlainText)
        self.job.finished.connect(self.finish)
        self.tabs.setCurrentIndex(0)
        self.status.setText("Running offline")
        self.log.clear()
        self.start_button.setEnabled(False)
        self.job.start()
        self.refresh()

    def finish(self):
        job, self.job = self.job, None
        policy = self.core.integrity
        row = dict(started=datetime.now().isoformat(timespec="seconds"), outcome=policy.reason,
                   duration=round(monotonic()-job.started, 2), attempted=policy.accepted,
                   confirmed=job.registry.trial.confirmed, rejected=policy.rejected)
        self.status.setText(f"{policy.reason} / Confirmed {row['confirmed']} / Rejected {row['rejected']}"
                            + (" / Review in Integrity" if policy.review else ""))
        if self.recording.isChecked():
            try:
                self.history.append(row)
            except (OSError, UnicodeError) as exc:
                self.log.appendPlainText(f"Could not save history / {exc}")
        self.refresh_history()
        self.start_button.setEnabled(not policy.review)
        job.deleteLater()

    def refresh_history(self):
        try:
            rows = self.history.read()[::-1]
        except (OSError, UnicodeError) as exc:
            self.log.appendPlainText(f"Could not read history / {exc}")
            return
        self.table.setRowCount(len(rows))
        fields = ("started", "outcome", "duration", "attempted", "confirmed", "rejected")
        for index, row in enumerate(rows):
            for col, field in enumerate(fields):
                self.table.setItem(index, col, W.QTableWidgetItem(str(row.get(field, ""))))

    def refresh(self):
        if self.tabs.currentIndex() == 0:
            cpu, ram, app, disk = self.resources.sample()
            self.meters.setText(f"CPU {cpu}   |   RAM {ram}   |   App RAM {app}\nStorage {disk}")
            if self.job:
                gate = self.core.integrity
                self.status.setText(f"Running offline / {monotonic()-self.job.started:.1f}s / Attempts {gate.accepted}")

    def open_replay(self):
        from midnight import Midnight as Replay
        if not self.replay:
            self.replay = Replay(self.folder / "ReplayHistory")
        self.replay.show()
        self.replay.raise_()

    def stop(self):
        if self.job:
            self.core.integrity.stop(self.job.token)

    def reset(self):
        if not self.job and self.core.integrity.review:
            self.core.integrity.acknowledge()
            self.scenario.setCurrentIndex(0)
            self.start_button.setEnabled(True)
            self.status.setText("Ready for a fresh run")

    def eventFilter(self, obj, event):
        if (self.job and isinstance(obj, W.QWidget) and obj.window() is self
                and event.type() == C.QEvent.KeyPress and event.key() == C.Qt.Key_Escape):
            self.stop()
            return True
        return super().eventFilter(obj, event)

    def closeEvent(self, event):
        if self.job:
            self.stop()
            self.job.finished.connect(self.close)
            event.ignore()
        else:
            if self.replay:
                self.replay.close()
            event.accept()


if __name__ == "__main__":
    app = W.QApplication(sys.argv)
    ui = Midnight()
    ui.show()
    sys.exit(app.exec())
