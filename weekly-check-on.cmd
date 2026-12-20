@echo off
rem Registers the weekly check (Sunday 19:00) in Task Scheduler. It only suggests; it never changes code or settings. Remove: schtasks /delete /tn infinite-buy-weekly-check /f
if not exist C:\mode\weekly-check mkdir C:\mode\weekly-check
schtasks /create /tn infinite-buy-weekly-check /sc weekly /d SUN /st 19:00 /tr "wscript.exe \"%~dp0weekly-check.vbs\"" /f
