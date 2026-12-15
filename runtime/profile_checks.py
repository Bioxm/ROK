"""Offline R2 acceptance checks using disposable profiles."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from PySide6 import QtTest, QtWidgets as W
from restoration import Midnight
from profiles import read_profile, profile_path


class ProfileNameChecks(TestCase):
    def test_reserved_devices_and_characters(self):
        with TemporaryDirectory() as folder:
            for name in ("con.txt", "PRN", "aux.Json", "NUL", "COM1", "lpt9.bak",
                         "COM\u00b9", "CONIN$", "CONOUT$", "A|B", "a?b", "x\x01y",
                         "A<B", 'A"B', "a" * 101):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    profile_path(Path(folder), name)

    def test_portable_names_and_length_boundary(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("COM10", "Console", "Auxiliary", "Food L7", "A.B",
                         "Bois \u00e9t\u00e9", "a" * 100):
                with self.subTest(name=name):
                    self.assertEqual(profile_path(root, f" {name} "), root / (name + ".json"))


class ProfileChecks(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ui = self.open_window()

    def open_window(self):
        w = Midnight(self.root)
        def close_window():
            with patch.object(W.QMessageBox, "question", return_value=W.QMessageBox.Discard):
                w.close()
        self.addCleanup(close_window)
        return w

    def test_import_versions_and_select_after_restart(self):
        w = self.ui
        for version in (1, 2, 3):
            src = self.root / f"Legacy {version}.json"
            data = json.dumps(dict(version=version, repeat=1, steps=[dict(module_id="gathering")]))
            src.write_text(data)
            self.assertTrue(w.load_profile(src))
            self.assertEqual(w.profile_name.text(), src.stem)
            w.editor.global_slots.set_value((("Food", version+5),))
            self.assertIsNotNone(w.save())
            self.assertEqual(src.read_text(), data)
        w.close()
        restored = self.open_window()
        self.assertEqual(restored.current, "Legacy 3")
        for i in range(3):
            restored.profile_list.activated.emit(i)
            self.assertEqual(restored.editor.global_slots.value(), (("Food", i+6),))
            self.assertEqual(restored.editor.plan().steps[0].allocation, ())

    def test_save_as_and_collision(self):
        w = self.ui
        self.assertIsNotNone(w.save())
        src = w.directory / "Default.json"
        before = src.read_bytes()
        w.editor.slots.set_value((("Gold", 8),))
        with patch.object(W.QInputDialog, "getText", return_value=("Gold", True)):
            w.save_as()
        self.assertEqual(src.read_bytes(), before)
        self.assertEqual(w.current, "Gold")
        with patch.object(w, "confirm", return_value=False) as ask:
            self.assertIsNone(w.save(name="Default"))
            ask.assert_called_once()
        self.assertEqual(src.read_bytes(), before)
        with patch.object(w, "confirm", return_value=True):
            w.save(name="Default")
        self.assertEqual(read_profile(src)[0].steps[0].allocation, (("Gold",8),))

    def test_cancel_auto_save(self):
        w = self.ui
        w.save()
        w.editor.name.setText("Edited")
        with patch.object(w, "confirm", return_value=False):
            w.start_button.click()
        self.assertIsNone(w.job)
        self.assertEqual(read_profile(w.directory/"Default.json")[0].steps[0].name, "Gathering")

    def test_bad_names(self):
        for bad in ("", "  ", "..", "A.", "CON", "X:foo", "../a", "a/b", "a\\b", "a*"):
            with self.assertRaises(ValueError):
                profile_path(self.root, bad)

    def test_malformed_import_retains_editor(self):
        w = self.ui
        src = self.root / "bad.json"
        before = w.snapshot()
        src.write_text(json.dumps(dict(version=3, repeat=1, steps=[dict(module_id="gathering")],
                                       global_slots=[["Gold", 99]])))
        self.assertFalse(w.load_profile(src))
        self.assertEqual(w.snapshot(), before)

    def test_limits_persist_and_scenario_resets(self):
        w = self.ui
        for field, value in zip(w.limits.values(), (2, 1, 4, 3)):
            field.setValue(value)
        w.scenario.setCurrentIndex(1)
        w.close()
        other = self.open_window()
        self.assertEqual([f.value() for f in other.limits.values()], [2,1,4,3])
        self.assertEqual(other.scenario.currentText(), "Normal")
        other.editor.global_slots.set_value((("Wood",7),("Food",6)))
        other.start_button.click()
        for _ in range(500):
            if other.job is None:
                break
            QtTest.QTest.qWait(10)
        self.assertIn("Session action limit reached / Confirmed 1 / Rejected 1", other.status.text())

    def test_capacity_rejection_clears_stale_rows(self):
        w = self.ui
        w.log.appendPlainText("Gathering / 2 of 2")
        w.editor.global_slots.set_value((("Wood",7),("Food",6)))
        w.capacity.setValue(1)
        w.start_button.click()
        self.assertEqual(w.log.toPlainText(), "")
        self.assertIn("Workflow rejected", w.status.text())
        self.assertIsNone(w.job)
        self.assertEqual(w.history.read(), [])

    def test_history_retention_default(self):
        for i in range(53):
            self.ui.history.append({"confirmed":i})
        self.assertEqual([row["confirmed"] for row in self.ui.history.read()], list(range(3,53)))

    def test_r1_sidecar_is_read_only(self):
        from PySide6.QtCore import QSettings
        folder = self.root / "Restoration840R1"
        folder.mkdir()
        src = folder / "workflow.json"
        src.write_text(json.dumps(dict(version=3, repeat=1, steps=[dict(module_id="gathering")])))
        sidecar = folder / "settings.ini"
        prefs = QSettings(str(sidecar), QSettings.IniFormat)
        prefs.setValue("global_slots", json.dumps([["Wood", 7], ["Food", 6]]))
        prefs.sync()
        before = src.read_bytes(), sidecar.read_bytes()
        self.assertTrue(self.ui.load_profile(src))
        self.assertIsNotNone(self.ui.save(name="R1 copy"))
        self.assertEqual(read_profile(self.ui.directory / "R1 copy.json")[1], (("Wood",7),("Food",6)))
        self.assertEqual((src.read_bytes(), sidecar.read_bytes()), before)
