@echo off
cd /d "%~dp0"
set "PULSE_PYTHON=%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
if exist "%PULSE_PYTHON%" (
  "%PULSE_PYTHON%" app\server.py --port 8766
) else (
  python app\server.py --port 8766
)
pause
