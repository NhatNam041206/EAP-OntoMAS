@echo off
rem Lan dau: tao moi truong Python va cai thu vien. Cac lan sau: mo thang web app.
cd /d "%~dp0"
set "PY=ontomas-run\.venv\Scripts\python.exe"
if exist "ontomas-run\.venv\da_cai.txt" goto run
where py >nul 2>nul && (set "SYS=py -3") || (set "SYS=python")
%SYS% -c "import sys; sys.exit(sys.version_info < (3, 11))"
if errorlevel 1 (
  echo Can Python 3.11 tro len. Tai tai https://www.python.org/downloads/ roi chay lai.
  pause
  exit /b 1
)
echo Dang cai thu vien, mat vai phut...
%SYS% -m venv ontomas-run\.venv || goto fail
"%PY%" -m pip install -r ontomas-run\requirements.txt || goto fail
echo ok> "ontomas-run\.venv\da_cai.txt"
:run
if not exist "ontomas-run\.env" copy "ontomas-run\.env.example" "ontomas-run\.env" >nul
call ontomas-web\chay.bat %*
exit /b
:fail
echo Cai dat chua xong. Xem dong loi o tren roi chay lai.
pause
exit /b 1
