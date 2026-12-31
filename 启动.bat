@echo off
setlocal
cd /d "%~dp0"
title MiLuDeKeyFlow

if not exist ".venv\Scripts\python.exe" goto setup
".venv\Scripts\python.exe" -c "import PySide6, cv2, numpy, mss, pynput, winrt.windows.media.ocr" >nul 2>nul
if not errorlevel 1 goto run

:setup
if exist ".venv\Scripts\python.exe" goto install
where py >nul 2>nul
if not errorlevel 1 goto use_py
where python >nul 2>nul
if errorlevel 1 goto fail
python -m venv .venv
goto after_venv

:use_py
py -3 -m venv .venv

:after_venv
if not exist ".venv\Scripts\python.exe" goto fail

:install
echo Installing dependencies. This can take a few minutes on the first run...
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto fail

:run
start "" ".venv\Scripts\pythonw.exe" app.py
exit /b 0

:fail
echo.
echo MiLuDeKeyFlow could not start.
echo Install Python 3.11 or newer, then run this file again.
echo If this is the first run, check the network connection.
pause
exit /b 1
