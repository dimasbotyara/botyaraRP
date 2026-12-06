@echo off
setlocal EnableExtensions
cd /d "%~dp0"
color 0A

if exist ".venv\Scripts\python.exe" goto :venv

where python >nul 2>nul
if errorlevel 1 goto :missing_python
python tools\check_updates.py
goto :done

:venv
".venv\Scripts\python.exe" tools\check_updates.py
goto :done

:missing_python
echo Python was not found. Run start.bat first to create the environment.
pause
exit /b 1

:done
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" echo If Dulwich is missing, run start.bat first to install project dependencies.
exit /b %RESULT%
