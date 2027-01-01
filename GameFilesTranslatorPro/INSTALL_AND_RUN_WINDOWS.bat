@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"

echo ================================================
echo  Game Files Translator Pro - Windows setup
echo ================================================
echo.

where py >nul 2>&1
if not errorlevel 1 (
    set "PYTHON=py -3"
) else (
    where python >nul 2>&1
    if errorlevel 1 goto :no_python
    set "PYTHON=python"
)

echo [1/3] Checking Python...
%PYTHON% -c "import sys; print('Python', sys.version.split()[0])"
if errorlevel 1 goto :failed

if not exist ".venv\Scripts\python.exe" (
    echo [2/3] Creating local virtual environment...
    %PYTHON% -m venv .venv
    if errorlevel 1 goto :failed
) else (
    echo [2/3] Using existing local virtual environment...
)

echo [3/3] Installing or updating dependencies...
.venv\Scripts\python.exe -m pip install --upgrade pip
if errorlevel 1 goto :failed
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto :failed

echo.
echo Starting Game Files Translator Pro...
echo.
.venv\Scripts\python.exe main.py
if errorlevel 1 goto :failed
exit /b 0

:no_python
echo.
echo ERROR: Python was not found.
echo Install Python 3.11, 3.12, or 3.13 and enable "Add Python to PATH".
echo Download: https://www.python.org/downloads/windows/
pause
exit /b 1

:failed
echo.
echo ERROR: Setup or program startup failed.
echo Check the message above, then try again.
pause
exit /b 1
