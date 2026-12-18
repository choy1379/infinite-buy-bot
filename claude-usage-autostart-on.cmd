@echo off
rem Starts the Claude usage widget when you log in to Windows (no admin rights needed).
set "LNK=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\claude-usage.cmd"
> "%LNK%" echo @call "%~dp0claude-usage.cmd"
echo Autostart enabled: %LNK%
pause
