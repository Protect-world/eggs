' Silent launcher for Windows: double-click to run, or copy this file into the Startup folder
'   %APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\
' If pythonw is not on PATH, replace "pythonw" below with the full path, e.g. "C:\Python312\pythonw.exe"
Option Explicit
Dim sh, fso, root
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
root = fso.GetParentFolderName(fso.GetParentFolderName(WScript.ScriptFullName))
sh.CurrentDirectory = root
sh.Run "pythonw -m eggs run", 0, False
