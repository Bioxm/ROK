@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe goto repair
.venv\Scripts\python.exe -c "import sys; assert sys.version_info[:2] == (3,14); from PySide6 import QtWidgets; import PIL, pytesseract, dotenv"
if errorlevel 1 goto repair
.venv\Scripts\python.exe runtime\restoration.py
exit /b %errorlevel%
:repair
echo Run Install.bat to install or repair the Python environment.
pause
exit /b 1
