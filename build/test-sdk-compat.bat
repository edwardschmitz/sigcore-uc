@echo off
dotnet run --project "%~dp0..\software\tools\sdk-compat-tests\SDK.Compatibility.Tests.csproj" -c Release
exit /b %errorlevel%
