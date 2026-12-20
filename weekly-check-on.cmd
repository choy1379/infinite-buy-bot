@echo off
rem Registers the daily check (07:30) and the weekly summary (Saturday 10:00) in Task Scheduler. They only suggest; they never change code or settings.
rem Remove: schtasks /delete /tn infinite-buy-daily-check /f  and  schtasks /delete /tn infinite-buy-weekly-check /f
if not exist C:\mode\weekly-check mkdir C:\mode\weekly-check
schtasks /create /tn infinite-buy-daily-check /sc daily /st 07:30 /tr "wscript.exe \"%~dp0weekly-check.vbs\" daily" /f
schtasks /create /tn infinite-buy-weekly-check /sc weekly /d SAT /st 10:00 /tr "wscript.exe \"%~dp0weekly-check.vbs\" weekly" /f
