@echo off
cd /d "%~dp0"
echo Installing NumPy for local audio analysis and UHD reference processing.
python -m pip install --only-binary=:all: "numpy>=2.0"
if errorlevel 1 echo Install a Python version with a compatible NumPy wheel and run this again.
pause
