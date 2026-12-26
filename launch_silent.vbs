Set fso = CreateObject("Scripting.FileSystemObject")
appDir = fso.GetParentFolderName(WScript.ScriptFullName)
pythonw = appDir & "\.venv\Scripts\pythonw.exe"
script = appDir & "\main.py"
If fso.FileExists(pythonw) Then
    CreateObject("WScript.Shell").Run """" & pythonw & """ """ & script & """", 0, False
Else
    CreateObject("WScript.Shell").Run "pythonw """ & script & """", 0, False
End If
