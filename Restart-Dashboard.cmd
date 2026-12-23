@echo off
cd /d "%~dp0"
python manage.py restart
if errorlevel 1 pause
