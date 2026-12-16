@echo off
setlocal
cd /d "%~dp0"
".venv\Scripts\python.exe" database_backup.py
pause
