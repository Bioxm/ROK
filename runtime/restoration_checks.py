import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import patch

from PIL import Image, ImageDraw
from PySide6 import QtCore, QtTest, QtWidgets

from integrity import inspect_frame
from local_records import History
from restoration import Midnight


class RestorationChecks(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.window = Midnight(self.root)
        def close_window():
            with patch.object(QtWidgets.QMessageBox, "question", return_value=QtWidgets.QMessageBox.Discard):
                self.window.close()
        self.addCleanup(close_window)

    def wait(self):
        for _ in range(600):
            if self.window.job is None:
                return
            QtTest.QTest.qWait(10)
        self.fail("Offline workflow did not end")

    def test_import_old_global_profile(self):
        old = self.root / "version1.json"
        old.write_text(json.dumps({"version":1,"repeat":1,"steps":[{"module_id":"gathering"}]}))
        original = old.read_bytes()
        self.assertTrue(self.window.load_profile(old))
        self.window.editor.global_slots.set_value((("Wood", 7), ("Food", 6)))
        self.window.start_button.click()
        self.wait()
        self.assertIn("Confirmed 2",self.window.status.text())
        self.assertEqual(old.read_bytes(),original)
        other = Midnight(self.root)
        try:
            self.assertEqual(other.editor.global_slots.value(),(("Wood",7),("Food",6)))
            self.assertEqual(other.editor.plan().steps[0].allocation,())
        finally:
            other.close()

    def test_stop_and_escape(self):
        self.window.editor.delay.setValue(12)
        self.window.start()
        QtTest.QTest.keyClick(self.window, QtCore.Qt.Key_Escape)
        self.wait()
        self.assertIn("Stopped",self.window.status.text())
        self.window.start()
        self.window.stop()
        self.wait()
        self.assertIn("Stopped",self.window.status.text())

    def test_fault_and_acknowledge(self):
        self.window.scenario.setCurrentText("Duplicate request")
        self.window.start()
        self.wait()
        self.assertIn("Duplicate request",self.window.status.text())
        self.assertFalse(self.window.start_button.isEnabled())
        self.window.reset()
        self.assertTrue(self.window.start_button.isEnabled())
        self.assertIsNone(self.window.job)

    def test_budget(self):
        self.window.editor.global_slots.set_value((("Food",7),("Food",7)))
        self.window.actions.setValue(1)
        self.window.start()
        self.wait()
        self.assertIn("Session action limit",self.window.status.text())
        self.assertEqual(self.window.history.read()[-1]["confirmed"],1)

    def test_recording_off(self):
        self.window.recording.setChecked(False)
        self.window.start()
        self.wait()
        self.assertEqual(self.window.history.read(),[])

    def test_history_bound_and_recovery(self):
        history = History(self.root / "keep.jsonl",2)
        history.path.write_text("malformed\n",encoding="utf8")
        for i in range(3):
            history.append({"i":i})
        self.assertEqual(history.read(),[{"i":1},{"i":2}])
        self.assertEqual(len(history.path.read_text().splitlines()),2)

    def test_replay_real_ocr_on_original_synthetic_fixture(self):
        path = self.root / "connection.png"
        image = Image.new("RGB",(800,450),"white")
        ImageDraw.Draw(image).text((45,45),"Connection lost",fill="black",font_size=44)
        image.save(path)
        self.assertEqual(inspect_frame(path,Event()).reason,"Connection lost")
        self.window.open_replay()
        replay = self.window.replay
        replay.begin([path])
        for _ in range(900):
            if replay.worker is None:
                break
            QtTest.QTest.qWait(10)
        self.assertIsNone(replay.worker)
        self.assertTrue(replay.held)
        replay.acknowledge()
        self.assertFalse(replay.held)

    def test_task_editor_preserves_order_and_explicit_slots(self):
        editor = self.window.editor
        editor.name.setText("Inherited")
        editor.add()
        editor.name.setText("Explicit")
        editor.slots.set_value((("Gold",8),))
        editor.move(-1)
        self.assertEqual([s.name for s in editor.plan().steps],["Explicit","Inherited"])
        self.assertEqual(editor.plan().steps[0].allocation,(("Gold",8),))

    def test_installer_retries_existing_environment(self):
        import sys
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
        self.addCleanup(sys.path.remove,sys.path[0])
        import setup_offline
        from subprocess import CalledProcessError
        with patch.object(setup_offline,"ROOT",self.root), patch("setup_offline.subprocess.run") as run:
            (self.root/".venv").mkdir()
            run.side_effect = [None,CalledProcessError(1,"pip"),None,None,None,None]
            with self.assertRaises(CalledProcessError):
                setup_offline.install()
            setup_offline.install()
            calls = [call.args[0] for call in run.call_args_list]
            self.assertEqual([cmd[2] for cmd in calls if cmd[1]=="-m"],
                             ["venv","pip","venv","pip","pip"])
            self.assertEqual(calls[-2][-1],"check")
