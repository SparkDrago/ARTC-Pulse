@echo off
rem Runs the documented Pulse deploy script and records its output for review.
cd /d "%~dp0"
echo Deploy started %date% %time% > "%~dp0deploy-log.txt"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\deploy.ps1" %* >> "%~dp0deploy-log.txt" 2>&1
echo EXIT_CODE=%errorlevel% >> "%~dp0deploy-log.txt"
