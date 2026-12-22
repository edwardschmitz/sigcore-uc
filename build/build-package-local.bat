@echo off
setlocal EnableExtensions
if "%~1"=="" (
 echo Usage: build-package-local VERSION
 exit /b 1
)
set "ROOT=%~dp0.."
set "SIGNING_KEY=%ROOT%\keys\sigcore_private.pem"
if not exist "%SIGNING_KEY%" (
 echo ERROR: Local signing key missing.
 exit /b 1
)
call "%~dp0build.bat" || exit /b 1
dotnet build "%ROOT%\software\SigCoreUpdateBuilder\SigCoreUpdateBuilder.csproj" -c Release || exit /b 1
"%ROOT%\build\update\Release\net8.0\SigCoreUpdateBuilder.exe" revB "%~1" "Local migration verification" "%SIGNING_KEY%" || exit /b 1
echo Local signed archive only: %ROOT%\build\update\updates\revB\%~1
