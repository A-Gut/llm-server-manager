@echo off
cd /d "%~dp0"
set LLM_SERVER_MANAGER_WRAPPER=1
:loop
where py >nul 2>&1
if %ERRORLEVEL%==0 (
  py -3 server.py
) else (
  python server.py
)
if %ERRORLEVEL% equ 75 (
  echo.
  echo Remote update restart — relaunching in this window...
  echo.
  goto loop
)
if %ERRORLEVEL% neq 0 pause
exit /b %ERRORLEVEL%
