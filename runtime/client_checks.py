"""Offline Universal Client Interface acceptance checks."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic
from unittest import TestCase
from unittest.mock import patch
import ast
import os
import hashlib
import json

from PIL import Image
from PySide6 import QtWidgets, QtTest, QtCore
from clients.contracts import ClientState, Code, Frame, FrameRequest, Geometry
from clients.replay import ReplayClient
from clients.unavailable import UnavailableClient
from midnight import Midnight
from integrity import Reading, inspect_image


class ClientChecks(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.path = self.folder / "private.png"
        Image.new("RGBA", (15, 9), (10, 22, 41, 80)).save(self.path)
        self.reader = ReplayClient()
        self.reader.open()
        self.addCleanup(self.reader.close)
        self.stop = Event()

    def read(self, path=None, deadline=None):
        return self.reader.read_frame(FrameRequest(path or self.path,
            monotonic()+10 if deadline is None else deadline), self.stop)

    def test_color_warning_before_balances(self):
        with patch("integrity.engine") as engine, patch("integrity.balances") as balances:
            scan = engine.return_value.image_to_string
            scan.side_effect = ["Loading 4%", "Network unstable, connection lost."]
            frame = Image.new("RGB", (1920, 1080))
            self.assertEqual(inspect_image(frame, self.stop).reason, "Connection lost")
            self.assertIs(scan.call_args.args[0], frame)
            self.assertEqual(scan.call_count, 2)
            balances.assert_not_called()

    def test_loading_is_not_connection_loss(self):
        with patch("integrity.engine") as engine, patch("integrity.balances", return_value=None):
            engine.return_value.image_to_string.side_effect = ["Loading 4%", "Network unstable"]
            self.assertEqual(inspect_image(Image.new("RGB", (80, 80)), self.stop).reason,
                             "Unknown screen or unreadable balances")

    def test_warning_scan_failure_and_cancellation(self):
        with patch("integrity.engine") as engine, patch("integrity.balances") as balances:
            scan = engine.return_value.image_to_string
            frame = Image.new("RGB", (80, 80))
            scan.side_effect = ["", RuntimeError("timeout")]
            self.assertEqual(inspect_image(frame, self.stop).reason, "Warning scan failed")
            scan.side_effect = lambda *a, **kw: self.stop.set() or ""
            self.assertEqual(inspect_image(frame, self.stop).reason, "Stopped")
            self.assertEqual(scan.call_count, 3)
            balances.assert_not_called()

    def test_warning_hold(self):
        with patch("midnight.inspect_rgb", return_value=Reading("Connection lost")):
            self.check_hold(self.path)

    def test_connection_evidence(self):
        source = os.getenv("ROK_CONNECTION_FIXTURE")
        if not source:
            self.skipTest("Set ROK_CONNECTION_FIXTURE to the private UCI-T08 PNG")
        path = Path(source)
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),
                         "8c1f1d64809dc1628845223f717bb54a81f057128d63b74ee0f9ec74582cc9ce")
        self.check_hold(path)

    def check_hold(self, path):
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        ui = Midnight(self.folder, self.reader)
        self.addCleanup(ui.close)
        ui.begin([path, self.path])
        loop = QtCore.QEventLoop()
        timer = QtCore.QTimer()
        timer.timeout.connect(lambda: None if ui.worker else loop.quit())
        timer.start(20)
        QtCore.QTimer.singleShot(15000, loop.quit)
        loop.exec()
        timer.stop()
        self.assertIsNone(ui.worker)
        session = ui.session
        self.assertEqual(session.reason, "Connection lost")
        self.assertTrue(ui.held)
        self.assertFalse(ui.files.isEnabled())
        self.assertFalse(ui.review.isHidden())
        ui.begin([self.path])
        self.assertIs(ui.session, session)
        ui.acknowledge()
        self.assertFalse(ui.held)
        self.assertTrue(ui.files.isEnabled())
        self.assertIsNone(ui.worker)
        events = [json.loads(line)["event"] for line in session.path.read_text().splitlines()]
        self.assertEqual(events, ["Start", "Rejected", "Connection lost", "Review acknowledged"])

    def test_rgb(self):
        for i, ext in enumerate(("png", "jpg", "webp"), 1):
            p = self.path.with_suffix("."+ext)
            if ext != "png":
                Image.new("RGB", (15,9), (10,22,41)).save(p)
            result = self.read(p)
            with Image.open(p) as im:
                self.assertEqual(result.rgb, im.convert("RGB").tobytes())
            self.assertEqual(result.geometry, Geometry(15,9,i))
            self.assertEqual(result.sequence, i)
            with self.assertRaises(AttributeError):
                result.sequence = 9

    def test_invalid(self):
        self.path.write_bytes(b"bad")
        result = self.read()
        self.assertEqual(result.code, Code.DECODE_FAILED)
        self.assertNotIn("private", repr(result))
        self.assertEqual(self.read(self.folder/"absent.jpg").code, Code.INVALID_SOURCE)
        self.assertEqual(self.read(self.folder/"bad.exe").code, Code.UNSUPPORTED)

    def test_bound(self):
        for width in (4000,4001):
            Image.new("1", (width,4000)).save(self.path)
            result = self.read()
            if width == 4000:
                self.assertEqual(len(result.rgb), 48_000_000)
            else:
                self.assertEqual(result.code, Code.FRAME_TOO_LARGE)

    def test_geometry(self):
        g = Geometry(20,30,4,(1,3,11,13))
        self.assertEqual(g.normalize(6,8,4), (.5,.5))
        for args in ((1,3,3),(11,5,4),(2,13,4),(-1,5,4)):
            self.assertEqual(g.normalize(*args).code, Code.INVALID_GEOMETRY)
        self.assertEqual(Geometry(5,5,1).normalize(1,1,1).code, Code.INVALID_GEOMETRY)
        with self.assertRaises(ValueError):
            Geometry(2,2,1,dpi=float("nan"))
        for data in (b"", bytearray(1800)):
            with self.assertRaises(ValueError):
                Frame(data,g,"id",1,1.)

    def test_lifecycle(self):
        self.reader.close()
        self.reader.close()
        self.assertEqual(self.read().code, Code.CLOSED)
        self.reader.open()
        self.reader.open()
        for t in (0,float("nan"),float("inf")):
            self.assertEqual(self.read(deadline=t).code, Code.TIMEOUT)
        self.stop.set()
        self.assertEqual(self.read().code, Code.CANCELLED)
        self.stop.clear()
        self.reader.clock = iter([0,0,2]).__next__
        self.assertEqual(self.read(deadline=1).code, Code.TIMEOUT)
        self.assertEqual(self.reader.sequence,0)

    def test_cancel_during_decode(self):
        original = Image.Image.tobytes
        def cancel(image):
            self.stop.set()
            return original(image)
        with patch.object(Image.Image, "tobytes", cancel):
            self.assertEqual(self.read().code, Code.CANCELLED)

    def test_unavailable(self):
        for kind in ("native_pc","ldplayer"):
            client = UnavailableClient(kind)
            self.assertEqual(client.open().code, Code.UNAVAILABLE)
            self.assertEqual(client.read_frame(None,None).code, Code.UNSUPPORTED)
            client.close()
            self.assertEqual(client.state, ClientState.UNAVAILABLE)
            caps = client.capabilities
            self.assertFalse(caps.live_input or caps.live_capture or caps.saved_frame_read)

    def test_isolation(self):
        for p in Path(__file__).with_name("clients").glob("*.py"):
            for node in ast.walk(ast.parse(p.read_text())):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    names = [node.module] if isinstance(node, ast.ImportFrom) else [a.name for a in node.names]
                    for name in names:
                        self.assertIn(name, {"dataclasses","typing","threading","math","time",
                                             "enum","PIL","pathlib","contracts"})
        with patch("socket.socket") as network, patch("subprocess.Popen") as process, \
             patch("ctypes.WinDLL", create=True) as native:
            self.assertIsInstance(self.read(), Frame)
            for call in (network, process, native):
                call.assert_not_called()

    def test_worker_cleanup(self):
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        ui = Midnight(self.folder, self.reader)
        self.addCleanup(ui.close)
        bad = self.folder/"missing.png"
        with patch("midnight.inspect_rgb", return_value=Reading("Balances read",(1,2,3,4))):
            ui.begin([self.path,bad])
            for _ in range(400):
                QtTest.QTest.qWait(10)
                if not ui.worker:
                    break
        self.assertIsNone(ui.worker)
        self.assertEqual(ui.session.accepted,1)
        self.assertEqual(ui.session.rejected,1)
        self.assertIsNone(ui.session.delta)
        self.assertFalse(ui.details.text())
        self.assertEqual(self.reader.state, ClientState.CLOSED)

    def test_webp_canvas_limit(self):
        p = self.folder/"large.webp"
        edge = (4095).to_bytes(3, "little")
        p.write_bytes(b"RIFF" + bytes(4) + b"WEBPVP8X" + bytes(8) + edge + edge)
        with patch("clients.replay.Image.open") as decoder:
            self.assertEqual(self.read(p).code, Code.FRAME_TOO_LARGE)
            decoder.assert_not_called()

    def test_close_while_busy(self):
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        ui = Midnight(self.folder, self.reader)
        started, release = Event(), Event()
        def wait_for_stop(*args):
            started.set()
            release.wait(2)
            return Reading("Balances read", (1,2,3,4))
        with patch("midnight.inspect_rgb", side_effect=wait_for_stop):
            ui.show()
            ui.begin([self.path, self.path])
            try:
                self.assertTrue(started.wait(2))
                self.assertFalse(ui.close())
            finally:
                release.set()
            for _ in range(300):
                QtTest.QTest.qWait(10)
                if not ui.worker:
                    break
        self.assertIsNone(ui.worker)
        self.assertEqual(ui.session.reason, "Stopped")
        self.assertEqual(ui.session.accepted, 0)
        self.assertFalse(ui.isVisible())
        self.assertEqual(self.reader.state, ClientState.CLOSED)
