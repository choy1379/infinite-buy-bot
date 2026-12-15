@echo off
schtasks /Delete /F /TN "tecl-auto-deploy" >nul 2>nul && echo Auto deploy disabled. || echo Auto deploy was not enabled.
