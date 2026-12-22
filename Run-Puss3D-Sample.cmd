@echo off
cd /d "%~dp0"
python cinema.py doctor
if errorlevel 1 exit /b %errorlevel%
python cinema.py run --source "K:\Movies\Puss in Boots 3D" --mode free --sample 10 --sample-at 300 --skip-greek --resolution 4k
pause
