@echo off
setlocal
cd /d "%~dp0.."
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
python "scripts\dashboard_server.py" --workspace . --open
exit /b %ERRORLEVEL%
