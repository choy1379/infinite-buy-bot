@echo off
rem Starts the Claude usage widget when you log in to Windows, with no cmd window flash (no admin rights needed).
set "S=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
del "%S%\claude-usage.cmd" 2>nul
> "%S%\claude-usage.vbs" echo CreateObject("WScript.Shell").Run """%~dp0claude-usage.cmd""", 0, False
echo Autostart enabled: %S%\claude-usage.vbs
pause
