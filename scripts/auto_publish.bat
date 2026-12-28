@echo off
setlocal
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0.."
if not exist "data\logs" mkdir "data\logs"
echo [%DATE% %TIME%] auto_publish task started>> "data\logs\auto_publish.log"
".venv\Scripts\python.exe" -m pipeline.cli auto_publish >> "data\logs\auto_publish.log" 2>&1
set RC=%ERRORLEVEL%
echo [%DATE% %TIME%] auto_publish exit=%RC%>> "data\logs\auto_publish.log"
exit /b %RC%
