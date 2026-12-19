@echo off
rem Run the floor commands from cmd.exe or PowerShell: code-manifest changed|diff|source|launch|schema|save|show
if defined PYTHONPATH (set "PYTHONPATH=%~dp0..;%PYTHONPATH%") else set "PYTHONPATH=%~dp0.."
py -3 -c "import sys;sys.exit(sys.version_info<(3,10))" >nul 2>&1 || goto :python
py -3 -m code_manifest %*
exit /b %errorlevel%
:python
python -c "import sys;sys.exit(sys.version_info<(3,10))" >nul 2>&1 || goto :none
python -m code_manifest %*
exit /b %errorlevel%
:none
echo code-manifest: Python 3.10 or newer was not found (tried py -3, python) 1>&2
exit /b 127
