@echo off
setlocal
cd /d "%~dp0.."
powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\new-project.ps1" %*
exit /b %ERRORLEVEL%
