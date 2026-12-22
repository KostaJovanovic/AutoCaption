' Started by the After Effects panel's Open in AutoCaption button with File.execute(), so After Effects never waits for it
' (system.callSystem waited, and After Effects froze). Runs "AutoCaption.cmd open @open.txt" with no window; open.txt holds
' the video's path (written by the panel as UTF-8, so any letters in it survive). The panel writes it to
' %APPDATA%\AutoCaption; panels installed before that write to the app's cache folder, so the newer of the two counts.
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
app = fso.GetParentFolderName(fso.GetParentFolderName(WScript.ScriptFullName))
req = sh.ExpandEnvironmentStrings("%APPDATA%") & "\AutoCaption\open.txt"
old = app & "\cache\open.txt"
If fso.FileExists(old) Then
    If Not fso.FileExists(req) Then
        req = old
    ElseIf fso.GetFile(old).DateLastModified > fso.GetFile(req).DateLastModified Then
        req = old
    End If
End If
sh.Run """" & app & "\AutoCaption.cmd"" open ""@" & req & """", 0, False
