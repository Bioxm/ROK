"""Optional offline RT1 test harness. Never import the working installation."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
RT1 = "e42958369937842c7b45b528eb553a6a12694e2d"
LNX = "2eeca9ed731dd80b458afd86a0c75a60c5c50a70"
TARGETS = {"RT1": (RT1, 67), "INF-LNX-001": (LNX, 69)}
MODEL = "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2"
PRIVATE = {"test_recorded_balances", "test_connection_evidence"}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def require(condition):
    if not condition:
        raise ValueError("validation failed")


def stage_candidate(source, dest, target):
    manifest = json.loads((HERE / "rt1.json").read_text())
    if target == "INF-LNX-001":
        manifest.update({
            "runtime/profiles.py": "18ce92a386e059971b31bd4c758530bf2447da509779b03729f79eea65c45cc6",
            "runtime/profile_checks.py": "a27dd1a390de8082a07d1487fd37d73fd22521e5ccb44e69cce3db9259caaf40",
        })
    require(len(manifest) == 41)
    for name, expected in manifest.items():
        path = source / name
        require(path.resolve().is_relative_to(source.resolve()) and path.is_file())
        data = path.read_bytes().replace(b"\r\n", b"\n")
        require(hashlib.sha256(data).hexdigest() == expected)
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def stage_private(folder, temp, env):
    # Only explicit local use. Do not follow paths from a candidate or a test log.
    require(not os.getenv("CI") and not os.getenv("GITHUB_ACTIONS"))
    root = folder.resolve(strict=True)
    require(not root.is_relative_to(HERE.parent))
    spec = json.loads((root / "fixtures.json").read_text(encoding="utf-8"))
    rows = []
    require(len(spec["balances"]) == 4)
    for i, entry in enumerate([spec["connection"], *spec["balances"]]):
        src = (root / entry["file"]).resolve(strict=True)
        require(src.parent == root and src.suffix.lower() == ".png")
        target = temp / f"image-{i}.png"
        shutil.copyfile(src, target)
        require(digest(target) == entry["sha256"])
        if i:
            require(len(entry["values"]) == 4 and all(type(n) is int for n in entry["values"]))
            rows.append(dict(file=target.name, values=entry["values"]))
        else:
            env["ROK_CONNECTION_FIXTURE"] = str(target)
    manifest = temp / "balances.json"
    manifest.write_text(json.dumps(rows))
    env["ROK_OCR_FIXTURES"] = str(manifest)


def worker(target):
    import unittest
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    require(app.platformName() == "offscreen")
    sys.path.insert(0, str(Path.cwd()))
    suite = unittest.defaultTestLoader.discover(".", pattern="*_checks.py")
    results = {}
    diagnostics = {}

    class Results(unittest.TestResult):
        def addSuccess(self, test):
            results[test.id()] = "passed"

        def addSkip(self, test, reason):
            results[test.id()] = "skipped"

        def addFailure(self, test, err):
            results[test.id()] = "failed"
            tb = err[2]
            at = []
            while tb:
                path = Path(tb.tb_frame.f_code.co_filename)
                if path.parent == Path.cwd():
                    at.append(f"{path.name}:{tb.tb_lineno}")
                tb = tb.tb_next
            diagnostics[test.id()] = [err[0].__name__, *at]
            super().addFailure(test, err)

        def addError(self, test, err):
            self.addFailure(test, err)

    result = Results()
    suite.run(result)
    # Never include exceptions, subtest parameter values, OCR output or paths.
    safe = {k: v for k, v in results.items()
            if all(p.isidentifier() for p in k.split("."))}
    ok = (len(safe) == result.testsRun == TARGETS[target][1] and result.wasSuccessful()
          and "failed" not in safe.values())
    skipped = {k.split(".")[-1] for k, v in safe.items() if v == "skipped"}
    ok &= skipped == (set() if os.getenv("ROK_CONNECTION_FIXTURE") else PRIVATE)
    Path("../results.json").write_text(json.dumps([bool(ok), safe,
        {k: v for k,v in diagnostics.items() if k in safe}]))


def report(folder, info, cases):
    if "failed" in cases.values():
        info["ok"] = False
    if not info["ok"] and "failed" not in cases.values():
        cases["infrastructure." + info["stage"]] = "failed"
    counts = {key: list(cases.values()).count(key) for key in ("passed", "failed", "skipped")}
    info.update(counts)
    xml = ET.Element("testsuite", name=info["target"], tests=str(len(cases)),
                     failures=str(counts["failed"]), skipped=str(counts["skipped"]),
                     time=str(info["seconds"]))
    for name, status in sorted(cases.items()):
        cls, _, method = name.rpartition(".")
        test = ET.SubElement(xml, "testcase", classname=cls, name=method)
        if status != "passed":
            ET.SubElement(test, "skipped" if status == "skipped" else "failure")
    ET.ElementTree(xml).write(folder / "junit.xml", encoding="utf-8", xml_declaration=True)
    (folder / "summary.json").write_text(json.dumps(dict(info, cases=cases), indent=2))
    checks = [f"{digest(folder / n)}  {n}\n" for n in ("summary.json", "junit.xml")]
    (folder / "SHA256SUMS").write_text("".join(checks), newline="\n")
    print(json.dumps(info), flush=True)
    return int(not info["ok"])


def main():
    p = argparse.ArgumentParser()
    p.add_argument("candidate", type=Path)
    p.add_argument("--target", choices=TARGETS, default="RT1")
    p.add_argument("--private", type=Path)
    p.add_argument("--wheels", type=Path)
    p.add_argument("--output", type=Path, default=Path("evidence"))
    args = p.parse_args()
    folder = args.output.resolve() / str(time.time_ns())
    folder.mkdir(parents=True, mode=0o700)
    start = time.monotonic()
    system = platform.system().lower()
    cases = {}
    info = dict(candidate=TARGETS[args.target][0], target=args.target,
                os=system, python=platform.python_version(),
                private=bool(args.private), ok=False, stage="preflight")
    try:
        require(system in ("linux", "windows") and info["python"] == "3.14.11")
        if args.private:
            require(not os.getenv("CI") and not os.getenv("GITHUB_ACTIONS"))
        lock = HERE / (system + ".lock")
        info["lock"] = digest(lock)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            src = root / "candidate"
            info["stage"] = "candidate"
            stage_candidate(args.candidate, src, args.target)
            env = {k: v for k, v in os.environ.items() if k.upper() in
                   {"PATH", "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATHEXT",
                    "PROGRAMFILES", "LANG", "LC_ALL", "SSL_CERT_FILE"}}
            env.update(dict.fromkeys(("HOME", "USERPROFILE", "TEMP", "TMP", "TMPDIR",
                                      "LOCALAPPDATA", "APPDATA", "XDG_CONFIG_HOME"), str(root)))
            env.update(QT_QPA_PLATFORM="offscreen", PYTHON_DOTENV_DISABLED="1",
                       OMP_THREAD_LIMIT="1", OMP_NUM_THREADS="1")
            info["stage"] = "ocr"
            exe = Path(os.getenv("TESSERACT_PATH") or shutil.which("tesseract") or "")
            require(exe.is_file())
            exe = exe.resolve()
            defaults = exe.parent / "tessdata" if system == "windows" else Path("/usr/share/tesseract-ocr/5/tessdata")
            tessdata = Path(os.getenv("TESSDATA_PREFIX") or defaults).resolve()
            require(digest(tessdata / "eng.traineddata") == MODEL)
            env.update(TESSERACT_PATH=str(exe), TESSDATA_PREFIX=str(tessdata))
            version = subprocess.check_output([exe, "--version"], env=env, timeout=10,
                                              stderr=subprocess.STDOUT).decode().splitlines()[0]
            version = version.split()[1].lstrip("v")
            allowed = {"windows": {"5.3.4.20240503", "5.3.4", "5.5.3.20260724"},
                       "linux": {"5.3.4"}}
            require(version in allowed[system])
            info.update(tesseract=version, english=MODEL)
            def run(command, timeout=300, cwd=root):
                subprocess.run(command, check=True, timeout=timeout, env=env, cwd=cwd,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            info["stage"] = "venv"
            venv = root / "venv"
            run([sys.executable, "-I", "-m", "venv", venv])
            py = venv / ("Scripts/python.exe" if system == "windows" else "bin/python")
            pip = [py, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check"]
            extra = ["--no-index", "--find-links", args.wheels.resolve()] if args.wheels else []
            info["stage"] = "install"
            run(pip + ["install", "--no-cache-dir", "--only-binary=:all:", "--no-deps",
                       "-r", lock] + extra, timeout=600)
            run(pip + ["check"])
            if args.private:
                info["stage"] = "fixtures"
                stage_private(args.private, root, env)
            info["stage"] = "regression"
            run([py, "-I", "-B", Path(__file__).resolve(), "_worker", args.target], cwd=src / "runtime")
            info["ok"], cases, info["failures"] = json.loads((src / "results.json").read_text())
            if info["ok"]:
                info["stage"] = "complete"
    except Exception:
        info["ok"] = False
    info["seconds"] = round(time.monotonic() - start, 3)
    return report(folder, info, cases)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "_worker" and sys.argv[2] in TARGETS:
        worker(sys.argv[2])
    else:
        sys.exit(main())
