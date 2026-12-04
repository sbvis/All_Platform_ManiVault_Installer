@echo off
setlocal
cd /d "%~dp0"

REM Prefer the Windows Python launcher when it provides a working Python 3.10+.
where py >nul 2>nul
if not errorlevel 1 (
    py -3 -c "import sys; raise SystemExit(sys.version_info < (3,10))" >nul 2>nul
    if not errorlevel 1 goto :use_py
)

REM The python command may be only the Microsoft Store execution alias.
where python >nul 2>nul
if not errorlevel 1 (
    python -c "import sys; raise SystemExit(sys.version_info < (3,10))" >nul 2>nul
    if not errorlevel 1 goto :use_python
)
goto :missing_python

:use_py
    py -3 "%~dp0Start.py" %*
goto :finished

:use_python
    python "%~dp0Start.py" %*

:finished
set "launcher_status=%errorlevel%"
if not "%launcher_status%"=="0" (
    echo.
    echo ManiVault Studio did not start. Read the error above, then press any key to close this window.
    pause >nul
)
exit /b %launcher_status%

:missing_python
echo Python 3.10 or newer was not found.
echo Install Python 3.10 or newer from https://www.python.org/downloads/windows/.
echo During installation, enable the Python launcher or add Python to PATH.
echo Then run Start.cmd again.
echo.
pause
exit /b 1
