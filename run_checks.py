"""Run all applicable offline reduced-source and restoration tests."""
from pathlib import Path
import os
import subprocess
import sys

env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONDONTWRITEBYTECODE="1")
runtime = Path(__file__).resolve().parent / "runtime"
raise SystemExit(subprocess.call([sys.executable, "-m", "unittest", "integrity_checks",
    "march_trial_checks", "aie_checks", "restoration_checks", "profile_checks",
    "correction_checks", "client_checks"], cwd=runtime, env=env))
