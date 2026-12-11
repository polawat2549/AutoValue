@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Please run START_WINDOWS.bat to set up AutoValue first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" database_viewer.py
if errorlevel 1 (
  echo Could not open database viewer. Check the error above.
  echo If port 8011 is busy, open http://127.0.0.1:8011/ in your browser.
)
pause
