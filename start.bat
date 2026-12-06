@echo off
setlocal EnableExtensions
cd /d "%~dp0"
color 0B

rem Ask the Python launcher for its latest installed Python 3 (3.12+ allowed).
set "PYTHON="
where py >nul 2>nul
if not errorlevel 1 (
    py -3 -c "import sys; sys.exit(sys.version_info < (3, 12))" >nul 2>nul
    if not errorlevel 1 set "PYTHON=py -3"
)

rem Fall back to PATH only if it points to a real supported interpreter.
if not defined PYTHON (
    where python >nul 2>nul
    if not errorlevel 1 (
        python -c "import sys; sys.exit(sys.version_info < (3, 12))" >nul 2>nul
        if not errorlevel 1 set "PYTHON=python"
    )
)

if not defined PYTHON goto :no_python

if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment...
    %PYTHON% -m venv .venv
    if errorlevel 1 goto :failed
)

if not exist ".venv\Scripts\python.exe" goto :invalid_venv
".venv\Scripts\python.exe" -c "import sys; sys.exit(sys.version_info < (3, 12))" >nul 2>nul
if errorlevel 1 goto :old_venv

".venv\Scripts\python.exe" tools\dependencies_ready.py
if errorlevel 1 (
    echo Installing missing Python dependencies...
    ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check --quiet -r requirements.txt
    if errorlevel 1 goto :failed
    ".venv\Scripts\python.exe" tools\dependencies_ready.py
    if errorlevel 1 goto :failed
)

echo Starting botyaraRP...
".venv\Scripts\python.exe" serve.py
if errorlevel 1 goto :failed
exit /b 0

:no_python
echo Python 3.12 or newer was not found. Install Python 3.12+ and try again.
pause
exit /b 1

:old_venv
echo The existing .venv uses Python older than 3.12. Remove .venv and run start.bat again.
pause
exit /b 1

:invalid_venv
echo Could not create .venv. Check the Python installation and write permissions.
pause
exit /b 1

:failed
echo.
echo Startup failed. Check Python 3.12+ and your internet connection for first-time setup.
pause
exit /b 1
