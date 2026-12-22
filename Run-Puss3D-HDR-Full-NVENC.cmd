@echo off
cd /d "%~dp0"
python cinema.py run --source "K:\Movies\Puss in Boots 3D" --mode free --resolution 4k --encoder nvenc --hdr-experiment --allow-full-hdr-experiment --skip-greek
pause
