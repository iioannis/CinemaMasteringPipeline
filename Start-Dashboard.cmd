@echo off
setlocal
cd /d "%~dp0"
title Cinema Mastering Studio v1.10.0
where python >nul 2>nul
if errorlevel 1 (
  echo Python was not found on PATH. Use your installed Python 3.15 or run python dashboard.py manually.
  pause
  exit /b 1
)
echo Opening Cinema Mastering Studio
echo Keep this console open while queued jobs execute.
python -u dashboard.py
if errorlevel 1 (
  echo Dashboard exited with an error. Read above for details.
  pause
)
