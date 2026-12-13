' Lanza ejecutar.ps1 sin abrir ninguna ventana (lo usa el Programador de tareas).
' Uso: wscript.exe oculto.vbs [Modo]
Dim sh, dir, modo
Set sh = CreateObject("WScript.Shell")
dir = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
modo = ""
If WScript.Arguments.Count > 0 Then modo = " -Modo " & WScript.Arguments(0)
sh.Run "powershell.exe -NoProfile -ExecutionPolicy Bypass -File """ & dir & "\ejecutar.ps1""" & modo, 0, False
