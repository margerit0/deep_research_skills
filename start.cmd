@echo off
setlocal
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start_project.ps1" %*
if errorlevel 1 (
    echo.
    echo Startup failed. Press any key to close this window.
    pause >nul
    exit /b 1
)
exit /b 0
