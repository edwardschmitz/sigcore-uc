@echo off
setlocal EnableExtensions
if "%~3"=="" (
    echo Usage: build-major-installer FROM_VERSION SIGCORE_VERSION TESTCENTRIX_VERSION [TESTCENTRIX_REPO]
    exit /b 2
)
set "TC=%~4"
if not defined TC set "TC=%~dp0..\..\TestCentrix"
set "SIGN_BUILD_LOG=%TEMP%\sigcore-major-signing-build.log"
echo Building SigCore signing helper...
dotnet build "%~dp0..\software\SigCoreUpdateBuilder\SigCoreUpdateBuilder.csproj" -c Release -v:q > "%SIGN_BUILD_LOG%" 2>&1
if errorlevel 1 (
    echo ERROR: UpdateBuilder build failed. See "%SIGN_BUILD_LOG%"
    exit /b 1
)
python -B "%~dp0..\software\tools\major-update\major-package.py" build "%~1" "%~2" "%~3" --sigcore-root "%~dp0.." --testcentrix-root "%TC%"
exit /b %errorlevel%
