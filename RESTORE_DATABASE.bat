@echo off
setlocal
cd /d "%~dp0"
echo Close all AutoValue servers and database viewers first.
set /p "backup_file=Paste the full backup .db path (without quotes): "
if not defined backup_file exit /b 1
".venv\Scripts\python.exe" database_backup.py --restore "%backup_file%"
pause
