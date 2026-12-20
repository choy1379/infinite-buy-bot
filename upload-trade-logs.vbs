' Runs tools\upload_trade_logs.py with no window (Task Scheduler calls this once a day). Output: state\upload-trade-logs.log
Set sh = CreateObject("WScript.Shell")
dir = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = dir
sh.Run "cmd /c py -3 tools\upload_trade_logs.py >> state\upload-trade-logs.log 2>&1", 0, True
