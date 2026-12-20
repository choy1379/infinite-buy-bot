' Runs tools\weekly_check.py with no window (Task Scheduler calls this every Sunday 19:00; see weekly-check-on.cmd).
Set sh = CreateObject("WScript.Shell")
dir = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = dir
sh.Run "cmd /c set PYTHONUTF8=1&& py tools\weekly_check.py >> C:\mode\weekly-check\run.log 2>&1", 0, True
