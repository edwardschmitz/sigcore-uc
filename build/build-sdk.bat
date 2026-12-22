@echo off
setlocal
set "ROOT=%~dp0.."
set "SDK_FEED=%ROOT%\build\sdk-packages"
if not "%~1"=="" set "SDK_FEED=%~f1"
dotnet pack "%ROOT%\software\libs\SigCoreSDK\SigCoreSDK.csproj" -c Release -o "%SDK_FEED%" -v minimal
if errorlevel 1 exit /b 1
echo SDK package: "%SDK_FEED%"
exit /b 0
