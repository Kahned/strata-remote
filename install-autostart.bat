@echo off
setlocal
rem Installs Strata Remote as a background app: starts silently at every logon
rem via a tiny entry in YOUR Windows startup folder. No admin rights, no
rem window, and nothing outside this folder + that one startup entry is
rem touched (Strata itself is not involved at all).
rem Remove with uninstall-autostart.bat.
cd /d "%~dp0"

set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "VBS=%STARTUP%\Strata Remote.vbs"

rem --- refuse to install while an instance is already running -------------
netstat -ano -p tcp | findstr ":8766" | findstr "LISTENING" >nul
if not errorlevel 1 (
    echo Strata Remote is already running on port 8766.
    echo Run stop-server.bat first, then run this script again.
    pause
    exit /b 1
)

rem --- find a windowless Python (pythonw.exe) ------------------------------
set "PW="
for /f "usebackq delims=" %%p in (`py -3 -c "import os,sys;print(os.path.join(os.path.dirname(sys.executable),'pythonw.exe'))" 2^>nul`) do set "PW=%%p"
if not defined PW for /f "delims=" %%p in ('where pythonw.exe 2^>nul') do set "PW=%%p"
if not defined PW (
    echo Could not find pythonw.exe. Install Python 3 ^(python.org or winget^),
    echo tick "Add to PATH", then run this script again.
    pause
    exit /b 1
)
if not exist "%PW%" (
    echo pythonw.exe was reported at "%PW%" but the file does not exist.
    pause
    exit /b 1
)

rem --- startup entry: runs windowless at every logon -----------------------
if not exist "%STARTUP%" (
    echo Startup folder not found: "%STARTUP%"
    pause
    exit /b 1
)
> "%VBS%" echo Set sh = CreateObject("WScript.Shell")
>> "%VBS%" echo sh.Run """%PW%"" ""%~dp0server.py""", 0, False

rem --- start it once now, without waiting for the next logon ---------------
start "" "%PW%" "%~dp0server.py"

echo Installed. "Strata Remote" now starts silently every time you log in.
echo It runs windowless; there is no console to open.
echo   Startup entry            : "%VBS%"
echo   Startup info + log       : %~dp0strata-remote.log
echo   Phone URL and access key : same file (key also in strata-key.txt)
echo To remove: uninstall-autostart.bat
pause