@echo off
rem Infra room status collector: publishes infra.json every 30s. Restarts it 30s after it dies. Started at logon by Startup\infra-room.vbs (hidden).
cd /d "%~dp0"
:loop
start "" /wait /min pythonw tools\meeting_infra.py
timeout /t 30 /nobreak >nul
goto loop
