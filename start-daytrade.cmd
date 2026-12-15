@echo off
cd /d "%~dp0"
call "%~dp0_py.cmd" || (pause & exit /b 1)
call "%~dp0stop-daytrade.cmd" >nul
if not exist state mkdir state
powershell -NoProfile -ExecutionPolicy Bypass -Command "$py = '%PY%'.Split(' '); $a = @($py[1..9] + '-m','laoer','daytrade') | Where-Object { $_ }; $p = Start-Process -FilePath $py[0] -ArgumentList $a -WorkingDirectory '%~dp0' -WindowStyle Hidden -PassThru; Set-Content -Path '%~dp0state\daytrade.pid' -Value $p.Id; 'Daytrade started (PID ' + $p.Id + '). Log: state\daytrade.log'"
