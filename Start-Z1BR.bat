@echo off
rem Starts the Z1BR local launcher. Everything runs from this PC: the client is
rem found through Steam, the servers from launcher\server. Pass --play to skip
rem the window, --check for a preflight report.
cd /d "%~dp0"
set "PY=python" & set "PYW=pythonw"
where py >nul 2>nul && (set "PY=py -3" & set "PYW=pyw -3")
if "%~1"=="" (
    start "" %PYW% launcher\z1br_launcher.py
) else (
    %PY% launcher\z1br_launcher.py %*
    pause
)
