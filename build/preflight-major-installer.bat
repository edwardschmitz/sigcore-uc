@echo off
setlocal EnableExtensions
if "%~3"=="" (
    echo Usage: preflight-major-installer IP_ADDRESS FROM_VERSION SIGCORE_VERSION
    exit /b 2
)
ssh "sigcoreuc@%~1" "sudo -n python3 - '%~2' '%~3'" < "%~dp0..\software\tools\major-update\major-preflight.py"
exit /b %errorlevel%
