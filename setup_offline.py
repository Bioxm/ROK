"""Install or repair the isolated Python 3.14 runtime."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROBE = ('import sys; assert sys.version_info[:2] == (3,14); '
         'from PySide6 import QtWidgets; import PIL, pytesseract, dotenv')


def install():
    if sys.version_info[:2] != (3, 14):
        raise RuntimeError("Run this installer with Python 3.14.")
    env = ROOT / ".venv"
    python = env / "Scripts" / "python.exe"
    # venv can repair an interrupted creation in the same directory.
    subprocess.run([sys.executable, "-m", "venv", str(env)], check=True)
    subprocess.run([str(python), "-m", "pip", "install", "-r",
                    str(ROOT / "requirements.txt")], check=True)
    subprocess.run([str(python), "-m", "pip", "check"], check=True)
    subprocess.run([str(python), "-c", PROBE], check=True)


if __name__ == "__main__":
    install()
