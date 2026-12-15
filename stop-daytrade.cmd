@echo off
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command "function Kill-Tree($id) { Get-CimInstance Win32_Process -Filter \"ParentProcessId=$id\" | ForEach-Object { Kill-Tree $_.ProcessId }; Stop-Process -Id $id -Force -ErrorAction SilentlyContinue }; $f = '%~dp0state\daytrade.pid'; if (Test-Path $f) { $id = [int](Get-Content $f); $c = (Get-CimInstance Win32_Process -Filter \"ProcessId=$id\").CommandLine; if ($c -and $c -match 'laoer' -and $c -match 'daytrade') { Kill-Tree $id; 'Daytrade stopped (PID ' + $id + ')' } else { 'PID ' + $id + ' is not a daytrade process (stale pid file removed).' } } else { 'Daytrade is not running.' }"
if exist state\daytrade.pid del state\daytrade.pid
exit /b 0
