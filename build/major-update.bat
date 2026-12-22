@echo off
setlocal EnableExtensions
if "%~3"=="" (
    echo Usage: major-update ACTION IP_ADDRESS VERSION
    echo Actions: status activate rollback resume-old abort-stage archive-rollback
    exit /b 2
)
python -B "%~dp0..\software\tools\major-update\major-remote.py" "%~1" "%~2" "%~3"
exit /b %errorlevel%
