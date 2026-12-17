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
if "%rc%"=="3" (
  echo [!] Some daytrade positions are still open. Starting the daytrade bot again so they stay watched.
  call "%~dp0start-daytrade.cmd"
) else if "%rc%"=="0" (
  echo Done. Daytrade is stopped. start-daytrade.cmd or a bot restart/deploy turns it on again.
) else (
  echo [!] Check the messages above. Daytrade is stopped.
)
pause
exit /b %rc%
