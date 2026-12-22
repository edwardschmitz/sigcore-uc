@echo off
setlocal EnableExtensions
python -B "%~dp0..\software\tools\major-update\test-major-package.py"
exit /b %errorlevel%
