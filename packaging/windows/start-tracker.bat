@echo off
"%~dp0python\python.exe" "%~dp0tools\dnft_windows.py"
set code=%errorlevel%
if not %code%==0 pause
exit /b %code%
