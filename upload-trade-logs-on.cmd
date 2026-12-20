@echo off
rem Daily 06:40: copy trade records (journal/book/closed daily logs) to the private market-data repo (trade-logs/). Log: state\upload-trade-logs.log
rem Remove: schtasks /delete /tn upload-trade-logs /f
schtasks /Create /F /SC DAILY /ST 06:40 /TN "upload-trade-logs" /TR "wscript.exe \"%~dp0upload-trade-logs.vbs\"" >nul && echo Daily upload enabled (06:40). || echo [!] Could not create the scheduled task.
