@echo off
setlocal EnableExtensions
cd /d "%~dp0"

color 0B

set "PYTHON=python"
where py >nul 2>nul
if not errorlevel 1 (
    py -3.12 --version >nul 2>nul
    if not errorlevel 1 set "PYTHON=py -3.12"
)

%PYTHON% -c "import sys; sys.exit(sys.version_info < (3, 12))"
if errorlevel 1 (
    echo Python 3.12 or newer is required. Install it and try again.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment...
    %PYTHON% -m venv .venv
    if errorlevel 1 goto :failed
)

call ".venv\Scripts\activate.bat"
python -c "import sys; sys.exit(sys.version_info < (3, 12))"
if errorlevel 1 (
    echo The existing virtual environment uses Python older than 3.12. Remove .venv and retry.
    pause
    exit /b 1
)
python tools\dependencies_ready.py
if errorlevel 1 (
    echo Installing missing Python dependencies...
    python -m pip install --disable-pip-version-check --quiet -r requirements.txt
    if errorlevel 1 goto :failed
    python tools\dependencies_ready.py
    if errorlevel 1 goto :failed
)

echo Starting botyaraRP...
python serve.py
if errorlevel 1 goto :failed
exit /b 0

:failed
echo.
echo Startup failed. Check Python 3.12 and your internet connection for first-time setup.
pause
exit /b 1
