"""Manual Windows Qt diagnosis. No client, credentials or private fixtures."""
import atexit
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile
import threading
import time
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


# The parent reserves time for staging, cleanup and the separate reporting step.
WORK_BUDGET = 450
CASE_LIMIT = 75
CHECKPOINT = Path("qt-progress.json")
PHASES = {"loading", "test", "between", "shutdown"}
STATES = {"setup_error", "unrun", "interrupted", "timeout", "crash", "invalid", "incomplete",
          "passed", "failed", "callback_fault", "unexpected_output", "budget"}


def atomic(path, data):
    temp = path.with_suffix(".tmp")
    with temp.open("xb") as stream:
        stream.write(json.dumps(data, separators=(",", ":")).encode())
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, path)


def unique_object(pairs):
    # The decoder calls this for every object, including nested worker reports.
    result = {}
    for key, value in pairs:
        require(key not in result)
        result[key] = value
    return result


def read_json(path, limit):
    require(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1)
    require(path.stat().st_size <= limit)
    return json.loads(path.read_bytes(), object_pairs_hook=unique_object)


def worker(index):
    folder = Path.cwd().parent
    snapshot = folder / "worker.json"
    signal = folder / "callback.flag"
    confirmed = folder / "shutdown.ok"
    names = selection(index)
    report = dict(started=[], passed=[], faults=[], clean=False)
    active = None
    phase = "loading"
    finished = False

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
        # An event delivered during a test can come from a previous window.
        report["faults"].append(dict(observed_during=active, phase=phase,
                                     origin="unknown" if kind == "callback" else "unittest",
                                     kind=kind, frames=frames[:12],
                                     error=name if name in FAILURES else "Other",
                                     job_attribute=attr == "job"))

    def callback(*err):
        # Independent of the JSON snapshot, including after the exit hook runs.
        try:
            signal.touch()
        except BaseException:
            os._exit(86)
        fault("callback", err)

    def finalize():
        if finished and sys.excepthook is callback:
            report["clean"] = report["clean"] and not report["faults"]
            atomic(snapshot, report)
            confirmed.write_bytes(b"complete")

    # Register before importing Qt so later registered teardown hooks run first.
    atexit.register(finalize)
    sys.excepthook = callback
    sys.unraisablehook = lambda e: callback(e.exc_type, e.exc_value, e.exc_traceback)
    threading.excepthook = lambda e: callback(e.exc_type, e.exc_value, e.exc_traceback)

    class Recorder(unittest.TestResult):
        def startTest(self, test):
            nonlocal active, phase
            active, phase = test.id(), "test"
            report["started"].append(active)
            super().startTest(test)

        def stopTest(self, test):
            nonlocal active, phase
            active, phase = None, "between"
            super().stopTest(test)
            atomic(snapshot, report)

        def addSuccess(self, test):
            report["passed"].append(test.id())
            super().addSuccess(test)

        def addError(self, test, err):
            fault("error", err)
            super().addError(test, err)

        def addFailure(self, test, err):
            fault("failure", err)
            super().addFailure(test, err)

    from PySide6 import QtCore, QtWidgets, __version__
    require(__version__ == QtCore.qVersion() == "6.12.1")
    app = QtWidgets.QApplication([])
    require(app.platformName() == "offscreen")
    sys.path.insert(0, str(Path.cwd()))
    suite = unittest.defaultTestLoader.loadTestsFromNames(names)
    require(suite.countTestCases() == len(names))
    result = Recorder()
    suite.run(result)
    phase = "shutdown"
    report["clean"] = result.wasSuccessful() and not result.skipped and not report["faults"]
    atomic(snapshot, report)
    finished = True


def fault_position(fault, started, previous):
    # Only a running test has an active method. Fixture errors may occur
    # outside a test, but unittest cannot emit assertions during shutdown.
    phase = fault["phase"]
    active = fault["observed_during"]
    kind = fault["kind"]
    require(phase in PHASES and kind in {"error", "failure", "callback"})
    require((phase == "test") == (active is not None))
    if kind == "failure":
        require(phase == "test")
    if phase == "shutdown":
        require(kind == "callback")
        return 2 * len(started) + 1
    if phase == "loading":
        return 0
    if phase == "between":
        # No exact index is recorded. Use the earliest possible boundary.
        position = max(2, previous + previous % 2)
        require(position <= 2 * len(started))
        return position
    require(active in started)
    return 2 * started.index(active) + 1


def validate(report, names):
    require(set(report) == {"started", "passed", "faults", "clean"})
    started = report["started"]
    require(isinstance(started, list) and started == names[:len(started)])
    require(isinstance(report["passed"], list))
    require(report["passed"] == [i for i in started if i in report["passed"]])
    require(type(report["clean"]) is bool and isinstance(report["faults"], list))
    require(len(report["faults"]) <= 64)
    previous = 0
    for fault in report["faults"]:
        require(set(fault) == {"observed_during", "phase", "origin", "kind",
                               "error", "frames", "job_attribute"})
        position = fault_position(fault, started, previous)
        require(position >= previous)
        previous = position
        expected = "unknown" if fault["kind"] == "callback" else "unittest"
        require(fault["origin"] == expected and fault["error"] in FAILURES)
        require(type(fault["job_attribute"]) is bool)
        require(not fault["job_attribute"] or fault["error"] == "AttributeError")
        require(isinstance(fault["frames"], list) and len(fault["frames"]) <= 12)
        for frame in fault["frames"]:
            require(type(frame) is list and len(frame) == 2)
            file, line = frame
            require(file in FILES and type(line) is int and 0 < line < 10000)
        if fault["kind"] != "callback":
            require(fault["observed_during"] not in report["passed"])
    if report["clean"]:
        require(not report["faults"] and report["passed"] == names)
    return report["clean"]


def monitor(command, cwd, env, timeout):
    # Discard bytes as they arrive. Never place worker output in logs or artifacts.
    noisy = threading.Event()

    def drain(pipe):
        try:
            with pipe:
                while pipe.read1(16384):
                    noisy.set()
        except OSError:
            noisy.set()

    proc = subprocess.Popen(command, cwd=cwd, env=env, stdout=subprocess.PIPE,
                      stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    reader = threading.Thread(target=drain, args=(proc.stdout,), daemon=True)
    reader.start()
    try:
        state = "crash" if proc.wait(timeout=timeout) else "complete"
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)
        state = "timeout"
    reader.join(timeout=2)
    return state, noisy.is_set() or reader.is_alive()


def has_setup_error(report):
    return any(f["phase"] == "loading" and f["kind"] == "error"
               for f in report["faults"])


def classify(process, report, names, flagged, noisy, confirmed):
    # Preserve the process outcome independently of the derived case label.
    require(process in {"complete", "timeout", "crash"})
    setup_error = False
    if report is not None:
        validate(report, names)
        # All selected methods belong to one class. A failed class fixture
        # can end unittest normally before startTest is called even once.
        setup_error = has_setup_error(report)
        if setup_error:
            require(not report["started"] and not report["passed"] and not report["clean"])
        if confirmed:
            require(setup_error or report["started"] == names)
            require(report["clean"] or report["faults"] or report["passed"] != names)
        require(flagged or not any(f["kind"] == "callback" for f in report["faults"]))
    if process != "complete":
        return process
    if flagged:
        return "callback_fault"
    if noisy:
        return "unexpected_output"
    if report is None:
        return "invalid"
    if not confirmed:
        return "incomplete"
    if setup_error:
        return "setup_error"
    return "passed" if report["clean"] else "failed"


def outcome(dest, names, state, noisy):
    flagged = (dest / "callback.flag").exists()
    marker = dest / "shutdown.ok"
    confirmed = (marker.is_file() and not marker.is_symlink()
                 and marker.stat().st_size == 8 and marker.read_bytes() == b"complete")
    try:
        report = read_json(dest / "worker.json", 65536)
        label = classify(state, report, names, flagged, noisy, confirmed)
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        report = None
        label = classify(state, None, names, flagged, noisy, confirmed)
    return dict(state=label, process=state, report=report, callback=flagged,
                unexpected_output=noisy, confirmed=confirmed)


REPLAY_ORIGINAL = "14dc4fd4bba33de7aa9275af87a7581a80442a31dec15aeb6fd3d38122b60574"
REPLAY_CORRECTED = "809c0f960428b09b42b04a1c20ed3f041c6b520e78d8eb109906c70750646b25"


def prepare_replay(dest):
    """Change only the verified temporary test fixture after normal staging."""
    fixture = dest / "runtime" / "restoration_checks.py"
    require(fixture.resolve().is_relative_to(dest.resolve()))
    data = normalized(fixture)
    require(sha(data) == REPLAY_ORIGINAL)
    old = b'''        for _ in range(900):
            if replay.worker is None:
                break
            QtTest.QTest.qWait(10)
'''
    new = b'''        def wait_for_idle(milliseconds):
            loop = QtCore.QEventLoop()
            deadline = QtCore.QDeadlineTimer(milliseconds, QtCore.Qt.TimerType.PreciseTimer)
            check = QtCore.QTimer()

            def check_state():
                if replay.worker is None or deadline.hasExpired():
                    loop.quit()

            check.timeout.connect(check_state)
            check.start(10)
            try:
                loop.exec()
                return replay.worker is None and not deadline.hasExpired()
            finally:
                check.stop()

        if not wait_for_idle(9000):
            pending = replay.worker
            if pending is None:
                self.fail("Replay cleared too late")
            finished = pending.isFinished()
            running = pending.isRunning()
            replay.stop()
            # Cleanup only. A late completion must never turn a timeout into a pass.
            drained = wait_for_idle(7000)
            if finished:
                self.fail("Replay finished but GUI completion was pending")
            if not running:
                self.fail("Replay worker state indeterminate at deadline")
            if not drained:
                self.fail("Replay worker still pending after cancellation grace")
            self.fail("Replay worker was running at deadline")
'''
    require(data.count(old) == 1)
    # Match the independently tested Windows fixture byte for byte.
    corrected = data.replace(old, new).replace(b"\n", b"\r\n")
    require(sha(corrected) == REPLAY_CORRECTED)
    fixture.write_bytes(corrected)
    require(sha(fixture.read_bytes()) == REPLAY_CORRECTED)


def run_case(index, harness, ocr, deadline):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        dest = root / "candidate"
        harness.stage_candidate(HERE.parent / "candidate", dest, "INF-LNX-001")
        prepare_replay(dest)
        env = {k: v for k, v in os.environ.items() if k.upper() in
               {"SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATHEXT",
                "PROGRAMFILES", "PATH", "LANG", "LC_ALL"}}
        env.update(dict.fromkeys(("HOME", "USERPROFILE", "TMP", "TEMP", "TMPDIR",
                                  "LOCALAPPDATA", "APPDATA", "XDG_CONFIG_HOME"), str(root)))
        env.update(QT_QPA_PLATFORM="offscreen", PYTHON_DOTENV_DISABLED="1",
                   OMP_THREAD_LIMIT="1", OMP_NUM_THREADS="1", TESSERACT_PATH=str(ocr),
                   TESSDATA_PREFIX=str(ocr.parent / "tessdata"))
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return empty("budget")
        command = [sys.executable, "-I", "-B", str(Path(__file__).resolve()),
                   "--worker", str(index)]
        state, noisy = monitor(command, dest / "runtime", env, min(CASE_LIMIT, remaining))
        return outcome(dest, selection(index), state, noisy)


def empty(state):
    return dict(state=state, process=None, report=None, callback=False,
                unexpected_output=False, confirmed=False)


def successful(row, index):
    require(set(row) == set(empty("unrun")) and row["state"] in STATES)
    for flag in ("callback", "unexpected_output", "confirmed"):
        require(type(row[flag]) is bool)
    state = row["state"]
    if row["process"] is None:
        require(state in {"unrun", "interrupted", "budget", "incomplete"})
        require(row == empty(state))
    else:
        expected = classify(row["process"], row["report"], selection(index),
                            row["callback"], row["unexpected_output"], row["confirmed"])
        require(state == expected)
    return state == "passed"


def may_continue(row):
    # A callback can be the primary label even when class setup failed.
    # Use the same stop decision for live collection and checkpoint replay.
    if row["state"] not in {"passed", "failed", "callback_fault"}:
        return False
    report = row["report"]
    return report is not None and not has_setup_error(report)


def validate_sequence(rows, finished):
    # An unfinished checkpoint can fall between any two atomic writes.
    require(rows[0]["state"] != "unrun")
    for index, row in enumerate(rows):
        state = row["state"]
        if state == "interrupted":
            require(not finished)
        if index:
            if not may_continue(rows[index - 1]):
                require(state == "unrun")
            elif finished:
                require(state != "unrun")


def collect(harness, ocr, version, deadline):
    rows = [empty("unrun") for _ in range(len(IDS) + 1)]
    progress = dict(tesseract=version, cases=rows, finished=False)
    require(not CHECKPOINT.exists())
    for i in range(len(rows)):
        rows[i] = empty("interrupted")
        atomic(CHECKPOINT, progress)
        if time.monotonic() >= deadline:
            rows[i] = empty("budget")
        else:
            try:
                rows[i] = run_case(i, harness, ocr, deadline)
                successful(rows[i], i)
            except Exception:
                rows[i] = empty("incomplete")
        atomic(CHECKPOINT, progress)
        if not may_continue(rows[i]):
            break
    progress["finished"] = True
    atomic(CHECKPOINT, progress)
    return all(successful(row, i) for i, row in enumerate(rows))


def summarize(progress, revision):
    require(re.fullmatch("[0-9a-f]{40}", revision))
    require(set(progress) == {"cases", "tesseract", "finished"})
    require(progress["tesseract"] in {"5.3.4", "5.3.4.20240503"})
    require(type(progress["finished"]) is bool)
    rows = progress["cases"]
    require(isinstance(rows, list) and len(rows) == len(IDS) + 1)
    # Validate every row, even after a failed case.
    checks = [successful(row, i) for i, row in enumerate(rows)]
    validate_sequence(rows, progress["finished"])
    return dict(candidate=PIN, replay_fixture_sha256=REPLAY_CORRECTED,
                workflow=revision, runner="windows-2025", python="3.14.11",
                qt="6.12.1", tesseract=progress["tesseract"], lock_lf=LOCK, english=MODEL,
                isolated=rows[:-1], ordered=rows[-1], finished=progress["finished"],
                ok=progress["finished"] and all(checks))


def publish():
    data = summarize(read_json(CHECKPOINT, 1048576), os.environ["GITHUB_SHA"])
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
    return 0 if data["ok"] else 1


def main():
    deadline = time.monotonic() + WORK_BUDGET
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
    return 0 if collect(harness, ocr, version, deadline) else 1


if __name__ == "__main__":
    try:
        if len(sys.argv) == 3 and sys.argv[1] == "--worker":
            worker(int(sys.argv[2]))
        elif sys.argv[1:] == ["--publish"]:
            sys.exit(publish())
        else:
            require(len(sys.argv) == 1)
            sys.exit(main())
    except Exception:
        sys.exit("Diagnostic incomplete. Check verified evidence if available.")
