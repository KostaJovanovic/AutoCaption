@echo off
rem Sets AutoCaption up on this PC: finds or offers Python, then autocaption\setup.py does the rest, asking before each step.
rem   setup.cmd             ask before each step
rem   setup.cmd --dry-run   show every command, change nothing
rem   setup.cmd --yes       don't ask
rem   setup.cmd --check     only say what is there and what is missing, as JSON lines (exit code 3: no Python)
setlocal
rem never a program that lies in the folder this was started from
set "NoDefaultCurrentDirectoryInExePath=1"
set "PYTHONPATH=%~dp0"
rem where Python's installer puts "py", for when it was installed a moment ago
set "PATH=%PATH%;%LOCALAPPDATA%\Programs\Python\Launcher"
set "PY="
for %%v in (3.14 3.13 3.12 3.15) do if not defined PY py -%%v -c "" >nul 2>nul && set "PY=py -%%v"
if defined PY goto run

for %%a in (%*) do if /i "%%~a"=="--check" exit /b 3
echo AutoCaption needs Python 3.12 or newer, and none was found.
echo   winget install -e --id Python.Python.3.14 (about 33 MB)
for %%a in (%*) do if /i "%%~a"=="--dry-run" exit /b 1
set "AGREE="
for %%a in (%*) do if /i "%%~a"=="--yes" (
    set "AGREE=--accept-source-agreements --accept-package-agreements"
    goto python
)
choice /m "Install it now"
if errorlevel 2 exit /b 1
:python
setlocal
rem the token that AutoCaption-Setup.exe hands to setup.py isn't for winget
set "AUTOCAPTION_SETUP_TOKEN="
winget install -e --id Python.Python.3.14 --source winget %AGREE% || goto failed
endlocal
set "PY=py -3.14"

:run
rem -P: this folder's app, also when started from inside another copy of it
%PY% -P -m autocaption.setup %*
set "RC=%ERRORLEVEL%"
rem started with a double click: keep the window open so the result can be read
if "%~1"=="" pause
exit /b %RC%

:failed
echo.
echo Python wasn't installed. Get it from https://www.python.org/downloads, then run setup again.
if "%~1"=="" pause
exit /b 1
