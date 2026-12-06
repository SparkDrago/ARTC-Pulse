@echo off
rem Signs the Vercel CLI in (interactive). Follow the prompts, then close this window.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\deploy.ps1" -Login
echo.
echo Vercel sign-in finished. You can close this window.
pause
