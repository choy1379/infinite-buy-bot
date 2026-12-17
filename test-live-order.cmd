@echo off
rem One-share REAL order test: buy 1 F, place the stop/target conditional order, wait for you to check the Toss app,
rem then cancel it and sell. Asks before buying. Does not touch TECL or the daytrade bot's ledger.
cd /d "%~dp0"
call "%~dp0_py.cmd" || (pause & exit /b 1)
%PY% -m laoer.daytrade.livetest
set "rc=%errorlevel%"
pause
exit /b %rc%
