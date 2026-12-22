@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0zip-sigcore-source.ps1"
if errorlevel 1 (
    echo.
    echo FAILED: source archive was not created.
    exit /b 1
)
