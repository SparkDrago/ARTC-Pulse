@echo off
rem Production deploy of Pulse via the documented script; output recorded for review.
cd /d "%~dp0"
echo Production deploy started %date% %time% > "%~dp0deploy-log.txt"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\deploy.ps1" -Production >> "%~dp0deploy-log.txt" 2>&1
echo EXIT_CODE=%errorlevel% >> "%~dp0deploy-log.txt"
