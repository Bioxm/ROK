"""Midnight offline restoration. All dispatches are synthetic."""
from datetime import datetime
from profiles import profile_path, read_profile
import os
import stat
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
        self.folder = folder if folder is not None else root / "Restoration840R2"
        self.legacy = root / "workflow.json"
        self.directory = self.folder / "profiles"
        self.current = None
        self.prefs = C.QSettings(str(self.folder / "settings.ini"), C.QSettings.IniFormat)
        self.history = History(self.folder / "history.jsonl")
        self.core = CoreServices()
        self.resources = Resources()
        self.job = self.replay = None
        self.setWindowTitle("Midnight | Alpha 8.4.0-R2.1")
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
        profiles = W.QHBoxLayout()
        edit.addLayout(profiles)
        self.profile_list = W.QComboBox()
        self.profile_list.setPlaceholderText("Open saved workflow")
        self.profile_list.activated.connect(self.select_profile)
        self.profile_name = W.QLineEdit("Default")
        profiles.addWidget(self.profile_list, 1)
        profiles.addWidget(W.QLabel("Workflow name"))
        profiles.addWidget(self.profile_name, 1)
        self.editor = WorkflowEditor()
        edit.addWidget(self.editor)
        actions = W.QHBoxLayout()
        edit.addLayout(actions)
        actions.addWidget(self.button("Import saved workflow", self.import_plan))
        actions.addWidget(self.button("Save workflow", self.save))
        actions.addWidget(self.button("Save As", self.save_as))
        self.notice = W.QLabel()
        self.notice.setTextFormat(C.Qt.PlainText)
        edit.addWidget(self.notice)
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
        self.recording.toggled.connect(self.persist_recording)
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
        self.limits = dict(minutes=self.minutes, actions=self.actions,
                           rate=self.rate, capacity=self.capacity)
        for key, field in self.limits.items():
            try:
                value = int(self.prefs.value(key, field.value()))
                if field.minimum() <= value <= field.maximum():
                    field.setValue(value)
            except (ValueError, TypeError, OverflowError):
                self.status.setText("Check Integrity settings")
            field.valueChanged.connect(self.persist_limits)
        self.original = self.snapshot()
        try:
            self.refresh_profiles()
            last = self.prefs.value("last_profile", "")
            if last:
                self.load_profile(profile_path(self.directory, last), managed=True)
        except (OSError, ValueError, TypeError) as exc:
            self.reject("Saved settings need review", exc)
        self.refresh()

    def persist_limits(self, *_):
        try:
            self.write_preferences({key: field.value() for key, field in self.limits.items()})
        except OSError as exc:
            self.reject("Integrity settings could not be saved", exc)
            W.QMessageBox.warning(self, "Settings were not saved",
                f"Check the settings folder permissions and try again. {exc}")

    def write_preferences(self, values):
        path = self.folder / "settings.ini"
        if path.exists():
            info = path.stat()
            if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_READONLY:
                raise OSError("settings.ini is read-only")
        prefs = C.QSettings(str(path), C.QSettings.IniFormat)
        for key, value in values.items():
            prefs.setValue(key, value)
        prefs.sync()
        if prefs.status() != C.QSettings.NoError:
            raise OSError("Windows could not write settings.ini")
        self.prefs = prefs

    def persist_recording(self, value):
        try:
            self.write_preferences({"recording": value})
        except OSError as exc:
            self.reject("History setting could not be saved", exc)
            W.QMessageBox.warning(self, "Settings were not saved",
                f"Check the settings folder permissions and try again. {exc}")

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

    def snapshot(self):
        return self.editor.plan(), self.editor.global_slots.value(), self.profile_name.text()

    def reject(self, title, error):
        self.log.clear()
        self.status.setText(f"{title} / {error}")
        self.tabs.setCurrentIndex(0)

    def refresh_profiles(self):
        names = sorted((p.stem for p in self.directory.glob("*.json")
                        if p.is_file() and not p.is_symlink()), key=str.casefold)
        self.profile_list.clear()
        self.profile_list.addItems(names)
        self.profile_list.setCurrentIndex(self.profile_list.findText(self.current or ""))

    def confirm(self, message):
        return W.QMessageBox.question(self, "Workflow profiles", message,
            W.QMessageBox.Yes | W.QMessageBox.No, W.QMessageBox.No) == W.QMessageBox.Yes

    def can_leave(self):
        return self.snapshot() == self.original or self.confirm("Discard unsaved workflow changes?")

    def select_profile(self, index):
        name = self.profile_list.itemText(index)
        self.profile_list.setCurrentIndex(self.profile_list.findText(self.current or ""))
        if self.can_leave():
            try:
                self.load_profile(profile_path(self.directory, name), managed=True)
            except ValueError as exc:
                self.reject("Profile rejected", exc)

    def import_plan(self):
        path, _ = W.QFileDialog.getOpenFileName(self, "Import workflow profile", str(self.legacy.parent), "JSON (*.json)")
        if path and self.can_leave():
            self.load_profile(Path(path))

    def remember(self, name):
        self.write_preferences({"last_profile": name})
        self.current = name
        self.refresh_profiles()

    def load_profile(self, path, managed=False):
        try:
            plan, slots = read_profile(path)
            self.editor.load(plan)
            self.editor.global_slots.set_value(slots if slots is not None else (("Food", 7),))
            self.profile_name.setText(path.stem)
            if managed:
                self.remember(path.stem)
            else:
                self.current = None
                self.profile_list.setCurrentIndex(-1)
            message = "Profile loaded" if managed else "Imported a copy. Save to keep it."
            if slots is None:
                message += " No stored globals. Verify Food L7 or enter the original slots."
            self.notice.setText(message)
            self.original = self.snapshot() if managed else None
            if not managed:
                self.tabs.setCurrentIndex(1)
            return True
        except (OSError, KeyError, TypeError, ValueError, RuntimeError) as exc:
            self.reject("Import rejected", exc)
            return False

    def save_as(self):
        name, ok = W.QInputDialog.getText(self, "Save As", "Workflow name", text=self.profile_name.text())
        if ok:
            self.save(name=name)

    def save(self, *, name=None):
        try:
            plan, fallback, label = self.snapshot()
            prepare(plan, fallback, self.capacity.value())
            path = profile_path(self.directory, label if name is None else name)
            store = WorkflowStore(path)
            changed = True
            if path.exists():
                if self.current and path == profile_path(self.directory, self.current):
                    changed = read_profile(path) != (plan, fallback)
                if changed and not self.confirm(f"Replace saved workflow '{path.stem}'?"):
                    return None
            if changed:
                store.save(plan, ("gathering",), global_slots=fallback)
            self.profile_name.setText(path.stem)
            try:
                self.remember(path.stem)
            except OSError as exc:
                self.current = path.stem
                self.original = self.snapshot()
                self.reject("Workflow saved, but selection could not be remembered", exc)
                W.QMessageBox.warning(self, "Settings were not saved", str(exc))
                return plan
            self.original = self.snapshot()
            self.notice.setText("Workflow saved")
            self.status.setText("Workflow saved")
            return plan
        except (OSError, KeyError, TypeError, ValueError, RuntimeError) as exc:
            self.reject("Workflow rejected", exc)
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
        self.tabs.widget(1).setEnabled(False)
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
        self.tabs.widget(1).setEnabled(True)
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
            if self.snapshot() != self.original:
                choice = W.QMessageBox.question(self, "Unsaved workflow",
                    "Save changes to this workflow before closing?",
                    W.QMessageBox.Save | W.QMessageBox.Discard | W.QMessageBox.Cancel,
                    W.QMessageBox.Cancel)
                if choice == W.QMessageBox.Cancel or (choice == W.QMessageBox.Save and self.save() is None):
                    event.ignore()
                    return
                if choice not in (W.QMessageBox.Save, W.QMessageBox.Discard):
                    event.ignore()
                    return
            if self.replay:
                self.replay.close()
            event.accept()


if __name__ == "__main__":
    app = W.QApplication(sys.argv)
    ui = Midnight()
    ui.show()
    sys.exit(app.exec())
