@echo off
setlocal EnableExtensions EnableDelayedExpansion

if "%~1"=="" (
    echo ERROR: IP address is required.
    echo Usage: cpypi IP_ADDRESS
    exit /b 1
)

set "ROOT=%~dp0.."
set "PI=sigcoreuc@%~1"
set "LAUNCHER_STOPPED=0"

cd /d "%ROOT%" || exit /b 1

for /f "delims=" %%V in ('ssh %PI% "readlink -f /opt/sigcore/current"') do set "REMOTE_VERSION_DIR=%%V"

if not defined REMOTE_VERSION_DIR (
    echo ERROR: Could not determine active SigCore version on Pi.
    exit /b 1
)

rem The 3.x launcher cannot safely be installed into a 2.x environment by devpi.
ssh %PI% "case '%REMOTE_VERSION_DIR%' in /opt/sigcore/versions/3.*) exit 0;; *) exit 1;; esac" || (
    echo ERROR: Active release is not 3.x. Complete the coordinated major installer before devpi.
    exit /b 1
)

rem The integrated active release must be migrated before this in-place developer deploy.
ssh %PI% "test -r '%REMOTE_VERSION_DIR%/config.json' && if grep -qi AutomationService '%REMOTE_VERSION_DIR%/config.json'; then exit 1; else test $? -eq 1; fi && if test -e /etc/apache2/conf-enabled/sigcore-automation.conf || test -L /etc/apache2/conf-enabled/sigcore-automation.conf || test -e /etc/apache2/sites-enabled/sigcore-operator.conf || test -L /etc/apache2/sites-enabled/sigcore-operator.conf; then exit 1; fi" || (
    echo ERROR: Legacy integrated release or Apache config still active. Complete the coordinated TestCentrix migration before devpi.
    exit /b 1
)
echo Deploying to %REMOTE_VERSION_DIR%...


rem Recover space left in the RAM-backed /tmp by any interrupted older deploy.
rem These five top-level /tmp names are the staging files used exclusively by cpypi.
ssh %PI% "rm -f /tmp/sigcoreserver /tmp/WebBridge /tmp/ModbusBridge /tmp/SigCoreUpdater /tmp/SigCoreLauncher" || goto :deployfail

rem Deployment stages one binary at a time. Require enough space for the largest
rem file plus 16 MiB headroom BEFORE stopping the installed Launcher.
set "MAX_STAGE_BYTES=0"
for %%F in ("build\server\publish\sigcoreserver" "build\webbridge\publish\WebBridge" "build\modbusbridge\publish\ModbusBridge" "build\updater\publish\SigCoreUpdater" "build\launcher\publish\SigCoreLauncher") do (
    if not exist "%%~F" (
        echo ERROR: Missing publish output: %%~F
        exit /b 1
    )
    if %%~zF GTR !MAX_STAGE_BYTES! set "MAX_STAGE_BYTES=%%~zF"
)
set /a REQUIRED_KIB=(MAX_STAGE_BYTES+1023)/1024+16384 >nul
ssh %PI% "df -Pk /tmp | awk -v needed=!REQUIRED_KIB! 'NR==2 {found=1; ok=($4>=needed)} END {exit (found && ok) ? 0 : 1}'"
if errorlevel 1 (
    echo ERROR: Insufficient or unverified deployment staging space. Launcher was not stopped.
    exit /b 1
)

ssh %PI% "sudo systemctl stop sigcorelauncher.service" >nul || goto :deployfail
set "LAUNCHER_STOPPED=1"

rem Stage ONE executable at a time: upload, install, delete its /tmp copy.
rem This avoids exhausting the Pi's 512 MB RAM-backed temporary filesystem.
call :upload_install "build\server\publish\sigcoreserver" "/tmp/sigcoreserver" "%REMOTE_VERSION_DIR%/sigcoreserver" || goto :deployfail
call :upload_install "build\webbridge\publish\WebBridge" "/tmp/WebBridge" "%REMOTE_VERSION_DIR%/WebBridge" || goto :deployfail
call :upload_install "build\modbusbridge\publish\ModbusBridge" "/tmp/ModbusBridge" "%REMOTE_VERSION_DIR%/ModbusBridge" || goto :deployfail
call :upload_install "build\updater\publish\SigCoreUpdater" "/tmp/SigCoreUpdater" "%REMOTE_VERSION_DIR%/SigCoreUpdater" || goto :deployfail
call :upload_install "build\launcher\publish\SigCoreLauncher" "/tmp/SigCoreLauncher" "/opt/sigcore/SigCoreLauncher" || goto :deployfail

ssh %PI% "sudo systemctl start sigcorelauncher.service" >nul || goto :deployfail
set "LAUNCHER_STOPPED=0"

echo Verifying...
ssh %PI% "sleep 2; systemctl is-active --quiet sigcorelauncher.service" || goto :deployfail

rem Deploy the main menu and Configuration website before activating new routes.
call "%~dp0cpywww.bat" "%~1" || goto :deployfail

rem Install SigCore-only website routes; TestCentrix owns its own proxy.
scp -q "software\UpdaterFiles\sigcore-website.conf" "software\UpdaterFiles\install-sigcore-website.sh" %PI%:/tmp/ || goto :deployfail
ssh %PI% "sudo /bin/sh /tmp/install-sigcore-website.sh /tmp/sigcore-website.conf; rc=$?; rm -f /tmp/install-sigcore-website.sh /tmp/sigcore-website.conf; exit $rc" || goto :deployfail

echo Done.
exit /b 0

:upload_install
set "SRC=%~1"
set "STAGE=%~2"
set "DEST=%~3"
if not exist "%SRC%" (
    echo ERROR: Publish output not found: %SRC%
    exit /b 1
)
echo Uploading %~nx1...
scp -q "%SRC%" %PI%:%STAGE% || exit /b 1
echo Installing %~nx1...
ssh %PI% "sudo install -m 755 %STAGE% %DEST% && rm -f %STAGE%" >nul || exit /b 1
exit /b 0

:deployfail
echo ERROR: Deploy failed.
echo Removing interrupted deployment staging files...
ssh %PI% "rm -f /tmp/sigcoreserver /tmp/WebBridge /tmp/ModbusBridge /tmp/SigCoreUpdater /tmp/SigCoreLauncher /tmp/install-sigcore-website.sh /tmp/sigcore-website.conf" >nul 2>&1
if "%LAUNCHER_STOPPED%"=="1" (
    echo Attempting to restart SigCore Launcher...
    ssh %PI% "sudo systemctl start sigcorelauncher.service" || echo WARNING: Launcher restart failed. Check the Pi.
)
echo WARNING: Some files may have been updated before the failure.
exit /b 1
