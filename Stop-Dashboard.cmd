@echo off
cd /d "%~dp0"
python manage.py stop
if errorlevel 1 pause
