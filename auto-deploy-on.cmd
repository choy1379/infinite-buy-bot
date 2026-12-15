@echo off
rem Auto deploy: every 5 minutes, pull main from GitHub when its "tests" check passed, then restart the bots.
rem Runs while you are logged in (like the bot autostart). Log: state\deploy.log. Turn off: auto-deploy-off.cmd
schtasks /Create /F /SC MINUTE /MO 5 /TN "tecl-auto-deploy" /TR "wscript.exe \"%~dp0auto-deploy.vbs\"" >nul && echo Auto deploy enabled (every 5 minutes). || echo [!] Could not create the scheduled task.
