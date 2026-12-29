@echo off
rem ============================================================
rem  Strata Remote - one-command setup (Windows)
rem  - checks Python
rem  - opens the firewall for your private network (if admin)
rem  - starts the server; the phone access key is created on
rem    first start and printed (also saved to strata-key.txt)
rem ============================================================
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo Python 3 was not found on PATH.
  echo Install it from https://www.python.org/downloads/
  echo ^(tick "Add python.exe to PATH"^) or run:  winget install Python.Python.3.12
  echo.
  pause
  exit /b 1
)

net session >nul 2>nul
if errorlevel 1 (
  echo Tip: not running as administrator - Windows may ask to allow
  echo      inbound access once; click "Allow" when it does.
  echo      ^(Re-run this file as administrator to add the rule automatically.^)
) else (
  netsh advfirewall firewall delete rule name="Strata Remote" >nul 2>nul
  netsh advfirewall firewall add rule name="Strata Remote" dir=in action=allow protocol=TCP localport=8765-8766 profile=private >nul 2>nul
  echo Firewall rule "Strata Remote" added for private networks.
)

echo.
echo Starting Strata Remote in a new window...
echo On first start it creates strata-key.txt and prints your phone
echo URL + key. Open that URL on your phone ^(same Wi-Fi^) and you are done.
echo.
start "" cmd /c start-server.bat