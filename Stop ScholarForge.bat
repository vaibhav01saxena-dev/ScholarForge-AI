@echo off
setlocal
set "PORT=8002"
set "APP_URL=http://127.0.0.1:%PORT%"

echo Stopping ScholarForge AI on port %PORT%...
powershell -NoProfile -Command "try { $r = Invoke-RestMethod -Uri '%APP_URL%/api/v1/status' -TimeoutSec 2; if ($r.platform -ne 'ScholarForge AI') { Write-Host 'Port %PORT% is not ScholarForge AI; aborting.'; exit 1 } } catch { Write-Host 'ScholarForge AI is not responding on %APP_URL%.'; exit 0 }; $conns = Get-NetTCPConnection -LocalPort %PORT% -State Listen -ErrorAction SilentlyContinue; foreach ($c in $conns) { Stop-Process -Id $c.OwningProcess -Force -ErrorAction SilentlyContinue; Write-Host ('Stopped PID ' + $c.OwningProcess) }"
exit /b 0
