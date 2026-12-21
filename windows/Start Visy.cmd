@echo off
setlocal
set "PYTHONUTF8=1"
cd /d "%~dp0.." || exit /b 1
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
    py -3.13 -m venv .venv || goto error
)
fc /b requirements.txt .venv\visy-installed.txt >nul 2>&1
if errorlevel 1 (
    "%PY%" -m pip install --only-binary=:all: -r requirements.txt || goto error
    copy /y requirements.txt .venv\visy-installed.txt >nul || goto error
)
"%PY%" -B windows_desktop.py
if errorlevel 1 goto error
exit /b 0

:error
echo Visy could not start. Check Python 3.13, Google Chrome and the installation details in README.md.
pause
exit /b 1
