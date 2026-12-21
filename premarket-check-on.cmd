@echo off
rem Registers the pre-market check in Task Scheduler (read-only; alerts only on problems). US: 22:25 and 23:25 KST (the script itself runs only when it is 09:15-09:45 in New York, so daylight saving is followed). KR: 08:55 KST.
rem Remove: schtasks /delete /tn infinite-buy-premarket-us-a /f  (also -us-b, -kr)
schtasks /create /tn infinite-buy-premarket-us-a /sc daily /st 22:25 /tr "wscript.exe \"%~dp0premarket-check.vbs\" us" /f
schtasks /create /tn infinite-buy-premarket-us-b /sc daily /st 23:25 /tr "wscript.exe \"%~dp0premarket-check.vbs\" us" /f
schtasks /create /tn infinite-buy-premarket-kr /sc daily /st 08:55 /tr "wscript.exe \"%~dp0premarket-check.vbs\" kr" /f
