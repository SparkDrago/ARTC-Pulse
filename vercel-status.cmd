@echo off
rem Reports Vercel CLI version and signed-in user (read-only).
cd /d "%~dp0"
set "VNODE=%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin\node.exe"
if not exist "%VNODE%" set "VNODE=node"
set "VCLI=%~dp0.deps\vercel-cli\node_modules\vercel\dist\index.js"
if exist "%LOCALAPPDATA%\Vercel\runtime\node_modules\vercel\dist\index.js" set "VCLI=%LOCALAPPDATA%\Vercel\runtime\node_modules\vercel\dist\index.js"
echo Checked %date% %time% > "%~dp0vercel-status.txt"
"%VNODE%" "%VCLI%" --version >> "%~dp0vercel-status.txt" 2>&1
"%VNODE%" "%VCLI%" whoami >> "%~dp0vercel-status.txt" 2>&1
echo EXIT_CODE=%errorlevel% >> "%~dp0vercel-status.txt"
