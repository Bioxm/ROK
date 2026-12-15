"""Offline Midnight workspace. No game client, hooks or input adapters."""
import os
import sys
import threading
from pathlib import Path
from PySide6 import QtCore as C, QtWidgets as W, QtGui as G
from integrity import Session, Reading, inspect_rgb
from clients.contracts import Client, FrameRequest, Diagnostic
from clients.replay import ReplayClient

ROOT = Path(__file__).resolve().parents[1]
LOGS = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / "RoKGathering" / "ReplayHistory"


class Worker(C.QThread):
    def __init__(self, path, reader: Client, deadline):
        super().__init__()
        self.path = path
        self.reader = reader
        self.request = FrameRequest(path, deadline)
        self.cancel = threading.Event()
        self.preview = None
        self.failure = None
        self.result = Reading("Read failed")

    def run(self):
        try:
            frame = self.reader.read_frame(self.request, self.cancel)
            if isinstance(frame, Diagnostic):
                self.failure = frame
                self.result = Reading(frame.message)
                return
            if self.cancel.is_set():
                return
            g = frame.geometry
            image = G.QImage(frame.rgb, g.width, g.height, 3*g.width, G.QImage.Format_RGB888)
            preview = image.scaled(650, 265, C.Qt.KeepAspectRatio).copy()
            self.result = inspect_rgb(frame, self.cancel)
            if not self.cancel.is_set():
                self.preview = preview
        except Exception:
            self.result = Reading("Screenshot inspection failed")


class Midnight(W.QWidget):
    def __init__(self, logs=LOGS, reader=None):
        super().__init__()
        self.logs = logs
        self.reader = ReplayClient() if reader is None else reader
        self.closing = False
        self.session = self.worker = None
        self.setWindowTitle("RoK Automation  /  Alpha 8.4.1")
        self.resize(860, 600)
        self.setStyleSheet("""
        QWidget {background:#0d1625;color:#ddeafa;font:10pt 'Segoe UI'}
        QLabel#title {font: bold 18pt 'Segoe UI';color:#8bc8ff}
        QPushButton,QSpinBox,QTabBar::tab {padding:9px 14px;background:#1d304a;border-radius:5px}
        QPushButton:hover,QTabBar::tab:selected {background:#25598a}
        QPushButton:disabled {color:#8191a5}
        QPushButton#stop {background:#922f40}
        QTabWidget::pane,QPlainTextEdit {border:1px solid #294361;padding:10px}
        """)
        outer = W.QVBoxLayout(self)
        outer.setContentsMargins(22,18,22,18)
        top = W.QHBoxLayout()
        outer.addLayout(top)
        title = W.QLabel("Midnight   /   Offline replay")
        title.setObjectName("title")
        top.addWidget(title)
        top.addStretch()
        top.addWidget(W.QLabel("LIVE INPUT LOCKED"))
        stop = W.QPushButton("Stop   Esc")
        stop.setObjectName("stop")
        stop.clicked.connect(self.stop)
        G.QShortcut(G.QKeySequence("Esc"), self, activated=self.stop)
        top.addWidget(stop)
        self.status = W.QLabel("Ready  /  Select your own saved screenshots.")
        self.status.setTextFormat(C.Qt.PlainText)
        outer.addWidget(self.status)
        tabs = W.QTabWidget()
        outer.addWidget(tabs)
        def page(name):
            panel = W.QWidget()
            tabs.addTab(panel,name)
            return W.QVBoxLayout(panel)
        dash = page("Dashboard")
        bar = W.QHBoxLayout()
        dash.addLayout(bar)
        self.files = W.QPushButton("Open screenshots")
        self.files.clicked.connect(self.choose)
        self.limit = W.QSpinBox()
        self.limit.setRange(1,120)
        self.limit.setValue(10)
        self.limit.setSuffix(" min")
        for item in (self.files,W.QLabel("Replay limit"),self.limit):
            bar.addWidget(item)
        self.net = W.QLabel("Estimated net change    --")
        self.net.setObjectName("title")
        dash.addWidget(self.net)
        self.details = W.QLabel()
        dash.addWidget(self.details)
        dash.addWidget(W.QLabel("Rounded balances include spending and other income. Sample frames are independent examples."))
        self.preview = W.QLabel("No frame loaded")
        self.preview.setAlignment(C.Qt.AlignCenter)
        dash.addWidget(self.preview,1)
        audit = page("Integrity")
        self.review = W.QPushButton("Acknowledge and reset")
        self.review.hide()
        self.review.clicked.connect(self.acknowledge)
        outer.insertWidget(2,self.review)
        self.held = False
        self.health = W.QLabel()
        audit.addWidget(self.health)
        audit.addWidget(W.QLabel("Warning text or an uncertain read ends replay. No automatic retries. OCR can miss warnings."))
        self.events = W.QPlainTextEdit()
        self.events.setReadOnly(True)
        audit.addWidget(self.events)
        path = W.QLabel(str(logs))
        path.setTextInteractionFlags(C.Qt.TextSelectableByMouse)
        audit.addWidget(path)
        self.timer = C.QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(200)
        self.tick()

    def acknowledge(self):
        if not self.held or self.worker:
            return
        self.held = False
        self.review.hide()
        self.session.record("Review acknowledged")
        self.events.appendPlainText("Review acknowledged. Select new files to restart.")
        self.status.setText("Ready for a new replay")
        for item in (self.files,self.limit):
            item.setEnabled(True)

    def choose(self):
        paths,_ = W.QFileDialog.getOpenFileNames(self,"Saved frames",str(getattr(self, "recent_folder", Path.home())),
                                                  "Screenshots (*.png *.jpg *.jpeg *.webp)")
        if paths:
            self.recent_folder = Path(paths[0]).parent
            self.begin(sorted(map(Path,paths)))

    def begin(self,paths):
        if self.held or self.worker or not paths:
            return
        self.closing = False
        try:
            self.session = Session(self.logs,self.limit.value()*60)
        except OSError:
            self.status.setText("Cannot create replay history")
            return
        self.queue = iter(paths)
        failure = self.reader.open()
        if failure:
            self.session.stop(failure.message)
        self.events.clear()
        self.net.setText("Estimated net change    --")
        self.details.clear()
        self.preview.clear()
        for item in (self.files,self.limit):
            item.setEnabled(False)
        self.advance()

    def advance(self):
        s = self.session
        path = next(self.queue,None) if s.permits("read_image") else None
        if path is None:
            self.reader.close()
            s.stop("Complete")
            self.status.setText(f"{s.reason}  /  {s.accepted} read, {s.rejected} rejected")
            self.events.appendPlainText(s.reason)
            self.held = s.reason in ("Manual review required","Connection lost")
            self.review.setVisible(self.held)
            for item in (self.files,self.limit):
                item.setEnabled(not self.held)
            self.tick()
            return
        self.status.setText("Reading  /  " + path.name)
        self.preview.clear()
        self.worker = Worker(path, self.reader, s.start+s.limit)
        self.worker.finished.connect(self.finish)
        self.worker.start()

    def finish(self):
        job,self.worker = self.worker,None
        s = self.session
        if s.permits("read_image"):
            if job.failure:
                s.record("Client failure", code=job.failure.code.value,
                         source=job.failure.source_id, operation=job.failure.operation)
            s.apply(job.failure.source_id if job.failure else job.path.name,job.result)
            if job.preview is not None and not s.reason:
                self.preview.setPixmap(G.QPixmap.fromImage(job.preview))
            self.events.appendPlainText(job.path.name + "  /  " + job.result.reason)
            if not s.reason and s.delta is not None:
                self.net.setText(f"Estimated net change    {sum(s.delta):+,}")
                self.details.setText("      ".join(f"{k} {v:+,}" for k,v in
                    zip(("Food","Wood","Stone","Gold"),s.delta)))
        if s.reason:
            self.details.clear()
            self.net.setText("Estimated net change    --")
            self.preview.clear()
            s.delta = None
        job.deleteLater()
        self.advance()
        if self.closing:
            self.close()

    def stop(self):
        if self.worker:
            self.session.stop("Stopped")
            self.worker.cancel.set()
            self.status.setText("Stopped  /  Discarding pending result")

    def tick(self):
        s = self.session
        if self.worker and not s.permits("read_image"):
            self.worker.cancel.set()
            self.status.setText(s.reason + "  /  Discarding pending result")
        self.health.setText("Local files only    |    Game disconnected    |    Retries disabled" +
            (f"\nRead {s.accepted}    Rejected {s.rejected}    Limit {s.limit//60} min    {s.reason or 'Running'}" if s else ""))

    def closeEvent(self,event):
        if self.worker:
            self.closing = True
            self.stop()
            event.ignore()
            return
        self.reader.close()
        event.accept()


def main():
    app = W.QApplication(sys.argv)
    window = Midnight()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
