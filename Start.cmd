@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
    python "%~dp0Start.py" %*
) else (
    py -3 "%~dp0Start.py" %*
)
exit /b %errorlevel%
