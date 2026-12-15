"""Regression checks for the approved R2 corrections."""
import json
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from PIL import Image
from PySide6 import QtGui, QtWidgets as W
from resource_session import balances
from restoration import Midnight


class CorrectionChecks(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ui = Midnight(self.root)
        def close():
            with patch.object(W.QMessageBox, "question", return_value=W.QMessageBox.Discard):
                self.ui.close()
        self.addCleanup(close)

    def close_event(self, choice):
        event = QtGui.QCloseEvent()
        with patch.object(W.QMessageBox, "question", return_value=choice):
            self.ui.closeEvent(event)
        return event.isAccepted()

    def test_close_cancel_discard_and_save(self):
        self.ui.editor.name.setText("Edited task")
        self.assertFalse(self.close_event(W.QMessageBox.Cancel))
        self.assertTrue(self.close_event(W.QMessageBox.Discard))
        self.assertFalse(self.ui.directory.exists())
        self.assertTrue(self.close_event(W.QMessageBox.Save))
        self.assertTrue((self.ui.directory / "Default.json").is_file())
        self.assertEqual(self.ui.snapshot(), self.ui.original)

    def test_failed_save_keeps_window_open(self):
        self.ui.profile_name.setText("../invalid")
        self.assertFalse(self.close_event(W.QMessageBox.Save))
        self.assertNotEqual(self.ui.snapshot(), self.ui.original)

    def test_readonly_settings_warn_and_recover(self):
        self.ui.actions.setValue(40)
        path = self.root / "settings.ini"
        before = path.read_bytes()
        os.chmod(path, stat.S_IREAD)
        try:
            with patch.object(W.QMessageBox, "warning") as warning:
                self.ui.actions.setValue(3)
                warning.assert_called_once()
            self.assertEqual(path.read_bytes(), before)
        finally:
            os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
        self.ui.persist_limits()
        other = Midnight(self.root)
        try:
            self.assertEqual(other.actions.value(), 3)
        finally:
            other.close()

    def test_unavailable_settings_folder_warns(self):
        with patch.object(self.ui, "write_preferences", side_effect=OSError("denied")), \
             patch.object(W.QMessageBox, "warning") as warning:
            self.ui.minutes.setValue(2)
            warning.assert_called_once()


class AuthenticScreenshotChecks(TestCase):
    @skipUnless(os.environ.get("ROK_OCR_FIXTURES"), "Set ROK_OCR_FIXTURES to a local fixture manifest")
    def test_recorded_balances(self):
        manifest = Path(os.environ["ROK_OCR_FIXTURES"])
        cases = json.loads(manifest.read_text(encoding="utf-8"))
        self.assertTrue(cases)
        for case in cases:
            with self.subTest(image=case["file"]):
                with Image.open(manifest.parent / case["file"]) as image:
                    self.assertEqual(balances(image), tuple(case["values"]))
