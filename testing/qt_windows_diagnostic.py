"""Manual Windows Qt diagnosis. No client, credentials or private fixtures."""
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
PIN = "2eeca9ed731dd80b458afd86a0c75a60c5c50a70"
LOCK = "a5a75231360308bbd28dc0296977dbae8be81d47bfcc05fa1f1f7753f52dfea8"
MODEL = "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2"
METHODS = (
    "test_budget", "test_fault_and_acknowledge", "test_history_bound_and_recovery",
    "test_import_old_global_profile", "test_installer_retries_existing_environment",
    "test_recording_off", "test_replay_real_ocr_on_original_synthetic_fixture",
    "test_stop_and_escape", "test_task_editor_preserves_order_and_explicit_slots",
)
IDS = ["restoration_checks.RestorationChecks." + name for name in METHODS]
FAILURES = {"AttributeError", "SystemError", "RuntimeError", "AssertionError",
            "TypeError", "ValueError", "OSError", "Other"}
FILES = {"restoration_checks.py", "restoration.py"}


def require(condition):
    if not condition:
        raise ValueError("diagnostic guard")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def normalized(file):
    require(file.is_file() and not file.is_symlink() and not file.is_junction())
    return file.read_bytes().replace(b"\r\n", b"\n")


def selection(index):
    require(0 <= index <= len(IDS))
    return IDS[:] if index == len(IDS) else [IDS[index]]


def worker(index):
    from PySide6 import QtCore, QtWidgets, __version__
    require(__version__ == QtCore.qVersion() == "6.12.1")
    app = QtWidgets.QApplication([])
    require(app.platformName() == "offscreen")
    sys.path.insert(0, str(Path.cwd()))
    names = selection(index)
    suite = unittest.defaultTestLoader.loadTestsFromNames(names)
    require(suite.countTestCases() == len(names))
    report = dict(started=[], passed=[], faults=[])
    current = None

    def fault(kind, err):
        frames = []
        tb = err[2]
        while tb:
            file = Path(tb.tb_frame.f_code.co_filename)
            if file.parent == Path.cwd() and file.name in FILES:
                frames.append([file.name, tb.tb_lineno])
            tb = tb.tb_next
        name = err[0].__name__
        attr = getattr(err[1], "name", None) if name == "AttributeError" else None
        report["faults"].append(dict(method=current, kind=kind, frames=frames[:12],
                                     error=name if name in FAILURES else "Other",
                                     job_attribute=attr == "job"))

    class Recorder(unittest.TestResult):
        def startTest(self, test):
            nonlocal current
            current = test.id()
            report["started"].append(current)
            super().startTest(test)

        def addSuccess(self, test):
            report["passed"].append(test.id())
            super().addSuccess(test)

        def addError(self, test, err):
            fault("error", err)
            super().addError(test, err)

        def addFailure(self, test, err):
            fault("failure", err)
            super().addFailure(test, err)

    def callback(*err):
        fault("callback", err)

    sys.excepthook = callback
    result = Recorder()
    suite.run(result)
    report["clean"] = result.wasSuccessful() and not result.skipped and not report["faults"]
    Path("../worker.json").write_text(json.dumps(report), encoding="utf-8")


def validate(report, names):
    require(set(report) == {"started", "passed", "faults", "clean"})
    require(report["started"] == names and isinstance(report["passed"], list))
    require(report["passed"] == [i for i in names if i in report["passed"]])
    require(type(report["clean"]) is bool and isinstance(report["faults"], list))
    for fault in report["faults"]:
        require(set(fault) == {"method", "kind", "error", "frames", "job_attribute"})
        require(fault["method"] in names and fault["error"] in FAILURES)
        require(fault["kind"] in {"error", "failure", "callback"})
        require(type(fault["job_attribute"]) is bool)
        require(isinstance(fault["frames"], list) and len(fault["frames"]) <= 12)
        for frame in fault["frames"]:
            require(type(frame) is list and len(frame) == 2)
            file, line = frame
            require(file in FILES and type(line) is int and 0 < line < 10000)
    return report["clean"] and report["passed"] == names and not report["faults"]


def run_case(index, harness, ocr):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        dest = root / "candidate"
        harness.stage_candidate(HERE.parent / "candidate", dest, "INF-LNX-001")
        env = {k: v for k, v in os.environ.items() if k.upper() in
               {"SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATHEXT",
                "PROGRAMFILES", "PATH", "LANG", "LC_ALL"}}
        env.update(dict.fromkeys(("HOME", "USERPROFILE", "TMP", "TEMP", "TMPDIR",
                                  "LOCALAPPDATA", "APPDATA", "XDG_CONFIG_HOME"), str(root)))
        env.update(QT_QPA_PLATFORM="offscreen", PYTHON_DOTENV_DISABLED="1",
                   OMP_THREAD_LIMIT="1", OMP_NUM_THREADS="1", TESSERACT_PATH=str(ocr),
                   TESSDATA_PREFIX=str(ocr.parent / "tessdata"))
        proc = subprocess.run([sys.executable, "-I", "-B", str(Path(__file__).resolve()),
                               "--worker", str(index)], cwd=dest / "runtime", env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=75)
        require(proc.returncode == 0)
        result = root / "candidate/worker.json"
        require(result.is_file() and not result.is_symlink() and result.stat().st_size <= 65536)
        report = json.loads(result.read_text(encoding="utf-8"))
        return report, validate(report, selection(index))


def publish(data):
    out = Path("qt-evidence")
    out.mkdir(exist_ok=False)
    raw = (json.dumps(data, indent=2) + "\n").encode()
    checks = (sha(raw) + "  summary.json\n").encode()
    allowed = {"summary.json": raw, "SHA256SUMS": checks}
    for name, content in allowed.items():
        with (out / name).open("xb") as stream:
            stream.write(content)
    require({p.name for p in out.iterdir()} == set(allowed))
    for name, content in allowed.items():
        f = out / name
        require(not f.is_symlink() and f.stat().st_nlink == 1 and f.read_bytes() == content)
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as stream:
        stream.write("verified=true\n")


def main():
    require(sys.flags.isolated and sys.dont_write_bytecode)
    require(sys.platform == "win32" and platform.python_version() == "3.14.11")
    require(os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("GITHUB_RUN_ATTEMPT") == "1")
    require(os.getenv("GITHUB_EVENT_NAME") == "workflow_dispatch")
    require(os.getenv("GITHUB_REF") == "refs/heads/main")
    revision = os.environ["GITHUB_SHA"]
    require(re.fullmatch("[0-9a-f]{40}", revision))
    require(sha(normalized(HERE / "windows.lock")) == LOCK)
    require(sha(normalized(HERE / "rt1.json")) ==
            "f8d5e4b0e092b3b74e5a299c7f8a053f5ace5c18450691ca1f99706780ec012b")
    require(sha(normalized(HERE / "run.py")) ==
            "a3c7c99cadda2b73d491c8c1b43b2527875f7258c7b77665f1788383a539d19a")
    sys.path.insert(0, str(HERE))
    import run as harness
    require(harness.LNX == PIN and Path(harness.__file__).resolve() == HERE / "run.py")
    ocr = Path(os.environ["TESSERACT_PATH"]).resolve(strict=True)
    require(sha((ocr.parent / "tessdata/eng.traineddata").read_bytes()) == MODEL)
    version = subprocess.check_output([ocr, "--version"], stderr=subprocess.STDOUT,
                                      timeout=10).decode().splitlines()[0].split()[1].lstrip("v")
    require(version in {"5.3.4", "5.3.4.20240503"})
    reports = []
    passed = True
    for index in range(len(IDS) + 1):
        report, success = run_case(index, harness, ocr)
        reports.append(report)
        passed = passed and success
    publish(dict(candidate=PIN, workflow=revision, runner="windows-2025", python="3.14.11",
                 qt="6.12.1", tesseract=version, lock_lf=LOCK, english=MODEL,
                 isolated=reports[:-1], ordered=reports[-1], ok=passed))
    return 0 if passed else 1


if __name__ == "__main__":
    try:
        if len(sys.argv) == 3 and sys.argv[1] == "--worker":
            worker(int(sys.argv[2]))
        else:
            require(len(sys.argv) == 1)
            sys.exit(main())
    except Exception:
        sys.exit("Diagnostic preflight or worker incomplete. No unverified output published.")
