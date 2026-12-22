@echo off
setlocal
cd /d "%~dp0"
python cinema.py run --source "K:\Movies\Puss in Boots 3D" --mode free --resolution 4k --sample 10 --sample-at 300 --hdr-experiment --skip-greek
pause
