@echo off
rem Schedules ONE run of the 1-share REAL order test at 2026-12-17 23:31 (KST, this PC's clock). The task deletes itself.
rem Log: state\livetest.log   Cancel before it runs: schtasks /delete /tn tecl-live-test /f
cd /d "%~dp0"
echo.
echo  At 2026-12-17 23:31 this PC will, with REAL money and without asking again:
echo    1. buy 1 share of F at market, place the stop/target conditional order, check it
echo    2. cancel it, sell the share at market, check nothing is left
echo    3. ONLY if every step was clean: turn dry_run off and restart the US daytrade bot LIVE (budget $5,600)
echo  TECL is not touched.
echo.
set "ok="
set /p "ok=Schedule it? Type y: "
if /i not "%ok%"=="y" (echo Cancelled. Nothing was scheduled. & pause & exit /b 1)
set "ROOT=%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference = 'Stop'; try { $at = Get-Date -Year 2026 -Month 12 -Day 17 -Hour 23 -Minute 31 -Second 0 -Millisecond 0; if ((Get-Date) -ge $at) { throw 'That time has already passed.' }; $pyw = Join-Path (Split-Path (& py -3 -c 'import sys; print(sys.executable)')) 'pythonw.exe'; if (-not (Test-Path $pyw)) { throw ('pythonw.exe not found: ' + $pyw) }; $a = New-ScheduledTaskAction -Execute $pyw -Argument '-m laoer.daytrade.livetest_auto 2026-12-17' -WorkingDirectory $env:ROOT.TrimEnd('\'); $t = New-ScheduledTaskTrigger -Once -At $at; $s = New-ScheduledTaskSettingsSet -WakeToRun -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 30); Register-ScheduledTask -TaskName 'tecl-live-test' -Action $a -Trigger $t -Settings $s -Force | Out-Null; 'Scheduled. Next run: ' + (Get-ScheduledTaskInfo -TaskName 'tecl-live-test').NextRunTime } catch { '[!] Not scheduled: ' + $_; exit 1 }"
pause
