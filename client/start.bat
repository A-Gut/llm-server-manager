@echo off
cd /d "%~dp0"
where py >nul 2>&1
if %ERRORLEVEL%==0 (
  py -3 client.py
) else (
  python client.py
)
if errorlevel 1 pause
