@echo off
rem AutoCaption on the system Python.
rem   AutoCaption.cmd               the window
rem   AutoCaption.cmd <command> ... the command line, see "AutoCaption.cmd --help"
rem If no Python 3.12+ (or, for the window, no pywebview) is found it offers to install it; nothing installs without a yes.
setlocal
rem never a program that lies in the folder this was started from
set "NoDefaultCurrentDirectoryInExePath=1"
set "PYTHONPATH=%~dp0"
set "PY="
for %%v in (3.14 3.13 3.12 3.15) do if not defined PY py -%%v -c "" >nul 2>nul && set "PY=py -%%v"
if not defined PY (
    call :ask "AutoCaption needs Python 3.12 or newer, and none was found. Install Python 3.14 now (with winget)?" || exit /b 1
    winget install -e --id Python.Python.3.14 || exit /b 1
    set "PY=py -3.14"
)
if not "%~1"=="" goto cli
%PY% -c "import webview" >nul 2>nul || (
    call :ask "The AutoCaption window needs pywebview, which is not installed for this Python. Install it now (pip install --user pywebview)?" || exit /b 1
    %PY% -m pip install --user pywebview || exit /b 1
)
rem -P: this folder's app, also when started from inside another copy of it
start "" %PY:py =pyw % -P -m autocaption gui
exit /b 0

:cli
%PY% -P -m autocaption %*
exit /b %ERRORLEVEL%

:ask
powershell -NoProfile -Command "Add-Type -AssemblyName PresentationFramework; if ([System.Windows.MessageBox]::Show('%~1', 'AutoCaption', 'YesNo') -ne 'Yes') { exit 1 }"
exit /b %ERRORLEVEL%
