' Runs tools\premarket_check.py with no window. Argument: us or kr; see premarket-check-on.cmd. Read-only check; alerts only when something is wrong.
Set sh = CreateObject("WScript.Shell")
dir = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = dir
mode = "us"
If WScript.Arguments.Count > 0 Then mode = WScript.Arguments(0)
sh.Run "cmd /c set PYTHONUTF8=1&& py -3 tools\premarket_check.py " & mode & " >> state\premarket-check.log 2>&1", 0, True
