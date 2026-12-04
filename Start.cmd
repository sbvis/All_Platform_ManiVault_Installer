@echo off
setlocal
cd /d "%~dp0"

REM Prefer the Windows Python launcher when it is available. If neither command
REM can start Python, keep this window open so the setup error can be read.
where py >nul 2>nul
if errorlevel 1 (
    where python >nul 2>nul
    if errorlevel 1 goto :missing_python
    python "%~dp0Start.py" %*
) else (
    py -3 "%~dp0Start.py" %*
)
set "launcher_status=%errorlevel%"
if not "%launcher_status%"=="0" (
    echo.
    echo ManiVault Studio did not start. Read the error above, then press any key to close this window.
    pause >nul
)
exit /b %launcher_status%

:missing_python
echo Python 3.10 or newer was not found.
echo Install Python from https://www.python.org/downloads/windows/ and enable the Python launcher or add Python to PATH.
echo Then run Start.cmd again.
echo.
pause
exit /b 1
