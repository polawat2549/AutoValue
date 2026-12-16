@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto install
py -3 -c "import sys; sys.exit(sys.version_info < (3,11))" >nul 2>&1
if not errorlevel 1 (
  py -3 -m venv .venv
  goto checkvenv
)
python -c "import sys; sys.exit(sys.version_info < (3,11))" >nul 2>&1
if errorlevel 1 (
  echo Install Python 3.11 or newer, then retry.
  pause
  exit /b 1
)
python -m venv .venv
:checkvenv
if not exist ".venv\Scripts\python.exe" (
  echo Could not create virtual environment.
  pause
  exit /b 1
)
:install
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
  echo Dependency installation failed. Check internet access and error above.
  pause
  exit /b 1
)
if defined AUTOVALUE_SETUP_GMAIL goto mail
if exist "%LOCALAPPDATA%\AutoValue\gmail.xml" goto mail
".venv\Scripts\python.exe" start.py
goto done
:mail
powershell.exe -NoLogo -NoProfile -ExecutionPolicy RemoteSigned -File ".\launch_mail.ps1"
:done
if errorlevel 1 echo Startup failed. Read the error above. If port 8000 is busy, close the other server.
pause
