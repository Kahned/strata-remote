@echo off
setlocal
rem Removes the Strata Remote startup entry and stops any running instance.
set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "VBS=%STARTUP%\Strata Remote.vbs"
if exist "%VBS%" (
    del "%VBS%"
    echo Startup entry removed - Strata Remote will no longer start at logon.
) else (
    echo No Strata Remote startup entry was found.
)
rem Stop a running instance the same safe way stop-server.bat does:
rem only the process listening on port 8766.
powershell -NoProfile -Command "$c = Get-NetTCPConnection -LocalPort 8766 -State Listen -ErrorAction SilentlyContinue; if ($c) { $c | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force; Write-Host ('Stopped Strata Remote (PID ' + $_.OwningProcess + ')') } } else { Write-Host 'Strata Remote is not running.' }"
echo.
echo To start it manually again: start-server.bat
pause