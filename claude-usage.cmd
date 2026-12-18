@echo off
rem Claude usage widget (always on top, 1-min refresh) + publishes usage.json for the dashboard. Reads local logs only (ccusage).
cd /d "%~dp0"
where pyw >nul 2>nul && (start "" pyw -3 tools\claude_usage.py) || start "" pythonw tools\claude_usage.py
