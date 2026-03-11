Option Explicit

Dim sh, fso, here, pywPath, cmd

Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

here = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = here

' Usar pythonw REAL en LocalAppData (evita el stub de WindowsApps)
pywPath = "C:\Users\CesarOrlandoCorreaCa\miniconda3\python.exe"

If fso.FileExists(pywPath) Then
    cmd = """" & pywPath & """ " & """" & here & "\gui_app.py" & """"
    sh.Run cmd, 0, False
Else
    ' Fallback: intentar launcher pyw
    sh.Run "pyw -3 gui_app.py", 0, False
End If

Set sh = Nothing
Set fso = Nothing
