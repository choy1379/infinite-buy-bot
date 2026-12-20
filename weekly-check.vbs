' Runs tools\weekly_check.py with no window. Argument: daily (every day 07:30) or weekly (Saturday 10:00); see weekly-check-on.cmd.
Set sh = CreateObject("WScript.Shell")
dir = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = dir
mode = "daily"
If WScript.Arguments.Count > 0 Then mode = WScript.Arguments(0)
sh.Run "cmd /c set PYTHONUTF8=1&& py tools\weekly_check.py " & mode & " >> C:\mode\weekly-check\run.log 2>&1", 0, True
