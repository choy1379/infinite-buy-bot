@echo off
rem Sell every US daytrade position at market (cancels its resting orders first), then leave the daytrade bot stopped.
rem TECL and shares you bought yourself are not touched.
cd /d "%~dp0"
call "%~dp0_py.cmd" || (pause & exit /b 1)
set "ok="
set /p "ok=Sell ALL US daytrade positions at market and stop the daytrade bot? Type y: "
if /i not "%ok%"=="y" (echo Cancelled. Nothing was done. & pause & exit /b 1)
call "%~dp0stop-daytrade.cmd"
%PY% -m laoer daytrade --sell-all
set "rc=%errorlevel%"
if "%rc%"=="0" (
  echo Done. Daytrade is stopped. start-daytrade.cmd or a bot restart/deploy turns it on again.
) else if "%rc%"=="4" (
  echo [!] No watched position is left, but check the messages above. Daytrade is stopped.
) else (
  echo [!] Selling did not finish. Starting the daytrade bot again so open positions stay watched.
  call "%~dp0start-daytrade.cmd"
)
pause
exit /b %rc%
