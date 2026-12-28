@echo off
setlocal
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0.."
if not exist "data\logs" mkdir "data\logs"
".venv\Scripts\python.exe" -m pipeline.cli collect >> "data\logs\collector.log" 2>&1
exit /b %ERRORLEVEL%
