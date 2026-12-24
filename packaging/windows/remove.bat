@echo off
"%~dp0python\python.exe" "%~dp0tools\dnft_setup.py" --remove %*
set code=%errorlevel%
if "%~1"=="" pause
exit /b %code%
