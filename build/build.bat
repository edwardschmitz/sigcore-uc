@echo off
setlocal EnableExtensions EnableDelayedExpansion

set "ROOT=%~dp0.."
set "LOG=%TEMP%\sigcore-build.log"

cd /d "%ROOT%" || exit /b 1

echo Publishing...
> "%LOG%" echo.

rem Existing Raspberry Pi build sequence. Do not change these publish settings.
call :publish "Server" "software\Server\SigCoreServer\SigCoreServer.csproj" || goto :fail
call :publish "WebBridge" "software\WebBridge\WebBridge.csproj" || goto :fail
call :publish "ModbusBridge" "software\ModbusBridge\ModbusBridge.csproj" || goto :fail
call :publish "Updater" "software\SigCoreUpdater\SigCoreUpdater.csproj" || goto :fail
call :publish "Launcher" "software\SigCoreLauncher\SigCoreLauncher.csproj" || goto :fail

rem The Windows desktop Control Panel and legacy Common installer are retired from
rem the product build. Build the independently versioned client package with build-sdk.
echo Build complete.
echo SDK package is built separately with build-sdk.
exit /b 0

:publish
set "NAME=%~1"
set "PROJECT=%~2"
echo   %NAME%...
set "START=%TIME%"
dotnet publish "%PROJECT%" -c Release -r linux-arm64 -v:q >> "%LOG%" 2>&1
if errorlevel 1 (
    echo   %NAME% FAILED.
    exit /b 1
)
set "END=%TIME%"
echo   %NAME% done.  [%START% - %END%]
exit /b 0

:fail
echo ERROR: Build failed.
echo Build details: %LOG%
exit /b 1
