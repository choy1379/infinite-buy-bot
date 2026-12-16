@echo off
cd /d "%~dp0"
call "%~dp0_py.cmd" || (pause & exit /b 1)
call "%~dp0stop-krtrade.cmd" >nul
if not exist state mkdir state
powershell -NoProfile -ExecutionPolicy Bypass -Command "$py = '%PY%'.Split(' '); $a = @($py[1..9] + '-m','laoer','krtrade') | Where-Object { $_ }; $p = Start-Process -FilePath $py[0] -ArgumentList $a -WorkingDirectory '%~dp0' -WindowStyle Hidden -PassThru; Set-Content -Path '%~dp0state\krtrade.pid' -Value $p.Id; 'KR daytrade (paper) started (PID ' + $p.Id + '). Log: state\krtrade.log'"
