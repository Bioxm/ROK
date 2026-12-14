import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from integrity import Session, Reading, classify


class IntegrityChecks(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now = 0
        self.s = Session(Path(tmp.name),60,lambda:self.now)

    def test_deny(self):
        self.assertFalse(self.s.permits("click"))
        self.assertFalse(self.s.permits("read_image"))

    def test_warning(self):
        for phrase in ("Please stop using third-party software","Verification required","Abnormal activity"):
            self.assertTrue(classify(phrase))
        self.s.apply("test",Reading(classify("captcha")))
        self.assertEqual(self.s.rejected,1)
        self.assertIn("Manual review",self.s.path.read_text())

    def test_timeout(self):
        self.now = 60
        self.assertFalse(self.s.permits("read_image"))

    def test_uncertain(self):
        self.s.apply("bad",Reading("Unknown"))
        self.assertFalse(self.s.permits("read_image"))

    def test_stop(self):
        self.s.stop("Stopped")
        self.s.apply("late",Reading("Balances read",(1,2,3,4)))
        self.assertIsNone(self.s.delta)
