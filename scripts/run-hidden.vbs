' Run a PowerShell script with no console window.
'
' Task Scheduler can only hide a window by running the task under an S4U principal
' (session 0), and registering one of those needs elevation -- Register-ScheduledTask
' returns "Access is denied" without it. wscript needs no rights at all: Run's second
' argument is the window style, and 0 means never draw one.
'
' Arg 0 is the .ps1 to run; anything after it is passed through as arguments.
' Waits for the script so the task's LastTaskResult reflects the real outcome.

Set sh = CreateObject("WScript.Shell")

If WScript.Arguments.Count = 0 Then
  WScript.Echo "usage: run-hidden.vbs <script.ps1> [args...]"
  WScript.Quit 2
End If

extra = ""
For i = 1 To WScript.Arguments.Count - 1
  extra = extra & " " & Chr(34) & WScript.Arguments(i) & Chr(34)
Next

cmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File " & _
      Chr(34) & WScript.Arguments(0) & Chr(34) & extra

WScript.Quit sh.Run(cmd, 0, True)
