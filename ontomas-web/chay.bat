@echo off
cd /d "%~dp0"
set "PY=..\ontomas-run\.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo Chua thay moi truong Python cua ontomas-run.
  echo Mo README.md cua ontomas-run va lam phan Cai dat truoc.
  pause
  exit /b 1
)
"%PY%" app.py %*
if errorlevel 1 pause
