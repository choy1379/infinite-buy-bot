@echo off
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$f = '%~dp0state\krtrade\engine.json'; if (Test-Path $f) { try { $j = Get-Content $f -Raw -Encoding UTF8 | ConvertFrom-Json; if ($j.positions.Count -gt 0) { '[!] WARNING: KR daytrade has an open paper position: ' + (($j.positions | ForEach-Object { $_.symbol }) -join ', ') + ' -- not watched while stopped (paper only, no real order).' } } catch { 'Could not read state\krtrade\engine.json: ' + $_ } }"
powershell -NoProfile -ExecutionPolicy Bypass -Command "function Kill-Tree($id) { Get-CimInstance Win32_Process -Filter \"ParentProcessId=$id\" | ForEach-Object { Kill-Tree $_.ProcessId }; Stop-Process -Id $id -Force -ErrorAction SilentlyContinue }; $f = '%~dp0state\krtrade.pid'; if (Test-Path $f) { $id = [int](Get-Content $f); $c = (Get-CimInstance Win32_Process -Filter \"ProcessId=$id\").CommandLine; if ($c -and $c -match 'laoer' -and $c -match 'krtrade') { Kill-Tree $id; 'KR daytrade stopped (PID ' + $id + ')' } else { 'PID ' + $id + ' is not a krtrade process (stale pid file removed).' } } else { 'KR daytrade is not running.' }"
if exist state\krtrade.pid del state\krtrade.pid
exit /b 0
