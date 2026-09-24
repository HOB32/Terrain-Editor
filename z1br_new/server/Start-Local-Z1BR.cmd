@echo off
setlocal
cd /d "%~dp0"
echo Starting the local Z1BR development client and loopback login services.
echo This build can start the client; playable-world support is still in development.
echo Leave this window open while testing. Close the game to stop the services.
echo.
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-console.ps1"
set "RUN_RESULT=%ERRORLEVEL%"
echo.
echo Local session ended with code %RUN_RESULT%.
pause
exit /b %RUN_RESULT%
