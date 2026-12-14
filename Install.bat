@echo off
cd /d "%~dp0"
py -3.14 setup_offline.py
if errorlevel 1 pause
