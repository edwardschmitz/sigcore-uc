@echo off
setlocal EnableExtensions
if "%~2"=="" (
    echo Usage: install-major-update IP_ADDRESS VERSION
    exit /b 2
)
python -B "%~dp0..\software\tools\major-update\major-remote.py" install "%~1" "%~2"
exit /b %errorlevel%
