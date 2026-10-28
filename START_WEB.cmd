@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 web\server.py --open
) else (
  python web\server.py --open
)
if errorlevel 1 (
  echo.
  echo Could not start the local web game. Install Python 3 and try again.
  pause
)
endlocal
