@echo off
rem Run the floor commands from cmd.exe or PowerShell: code-manifest changed|diff|source|launch|schema|save|show
rem Nothing is taken from the current folder, which is the project being explained: cmd is told not to look
rem there, PATH keeps its full entries only, PYTHONPATH is dropped and the floor is started by file, not -m.
setlocal DisableDelayedExpansion
set "NoDefaultCurrentDirectoryInExePath=1"
set "PYTHONPATH="
rem Asked in a called label: cmd takes a batch file called as "name" to lie in the current folder.
call :here
set "cm_path="
set "cm_rest=%PATH:"=%"
:entry
set "cm_line=%cm_rest%"
set "cm_rest="
set "cm_entry="
if not defined cm_line goto :cleaned
for /f "tokens=1* delims=;" %%A in ("%cm_line%") do (set "cm_entry=%%A" & set "cm_rest=%%B")
if not defined cm_entry goto :cleaned
rem A full entry starts with a drive and a slash, or with two backslashes.
if "%cm_entry:~1,2%"==":\" goto :keep
if "%cm_entry:~1,2%"==":/" goto :keep
if "%cm_entry:~0,2%"=="\\" goto :keep
goto :entry
:keep
set "cm_path=%cm_path%%cm_entry%;"
goto :entry
:cleaned
set "PATH=%cm_path%"
py -3 -c "import sys;sys.exit(sys.version_info<(3,10))" >nul 2>&1 || goto :python
py -3 "%cm_here%run_floor.py" %*
exit /b %errorlevel%
:python
python -c "import sys;sys.exit(sys.version_info<(3,10))" >nul 2>&1 || goto :none
python "%cm_here%run_floor.py" %*
exit /b %errorlevel%
:none
echo code-manifest: Python 3.10 or newer was not found (tried py -3, python) 1>&2
exit /b 127
:here
set "cm_here=%~dp0"
exit /b 0
