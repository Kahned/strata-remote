@echo off
rem Stops ONLY the process listening on port 8766 (Strata Remote).
powershell -NoProfile -Command "$c = Get-NetTCPConnection -LocalPort 8766 -State Listen -ErrorAction SilentlyContinue; if ($c) { $c | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force; Write-Host ('Stopped Strata Remote (PID ' + $_.OwningProcess + ')') } } else { Write-Host 'Strata Remote is not running.' }"
pause