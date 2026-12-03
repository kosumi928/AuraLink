Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
pythonw = baseDir & "\.venv\Scripts\pythonw.exe"
trayPy = baseDir & "\tray_app.py"

If fso.FileExists(pythonw) Then
    shell.Run """" & pythonw & """ """ & trayPy & """", 0, False
Else
    shell.Run "cmd /c """ & baseDir & "\start.bat""", 1, False
End If
