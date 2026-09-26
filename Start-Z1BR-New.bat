@echo off
rem Z1BR (new) - the BR1315 build on the Steam H1Z1 client (z1br_new\server).
rem First run prepares an isolated client from Steam H1Z1 in %LOCALAPPDATA%\z1br-new\client
rem (Steam's own files are never changed), then starts the loopback services and the game.
rem   Start-Z1BR-New.bat               lobby / customise screen (show off skins)
rem   Start-Z1BR-New.bat --combat      practice zone
rem   Start-Z1BR-New.bat --auto-login  skip the login click
rem Time of day: static in the menu and the combat zone. Set Z1BR_TIME_OF_DAY=HH:MM before running
rem (default 13:00 = 1 pm); Z1BR_TIME_FLOW=1 lets the clock run from that time instead.
setlocal
cd /d "%~dp0"
set "PY=python"
where py >nul 2>nul && set "PY=py -3"
if not defined Z1BR_TIME_OF_DAY set "Z1BR_TIME_OF_DAY=13:00"

if not exist "%LOCALAPPDATA%\z1br-new\client\PreviewAssets\data_x64_0.pack2" (
    echo Preparing the Z1BR ^(new^) client from Steam H1Z1 - first run only...
    %PY% z1br_new\setup_client.py || goto :failed
)

echo Starting Z1BR (new): login 127.0.0.1:1115, world 1117, time of day %Z1BR_TIME_OF_DAY% (static).
echo Leave this window open while playing. Closing the game stops the services.
echo.
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "& '%~dp0z1br_new\server\start-console.ps1' %*"
set "RUN_RESULT=%ERRORLEVEL%"
echo.
echo Session ended with code %RUN_RESULT%.
pause
exit /b %RUN_RESULT%

:failed
echo Client preparation failed - see the messages above.
pause
exit /b 1
