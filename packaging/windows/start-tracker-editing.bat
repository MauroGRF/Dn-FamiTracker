@echo off
"%~dp0python\python.exe" "%~dp0tools\dnft_windows.py" --allow-write
if errorlevel 1 pause
