param([int]$Port=8875)
$repo=Split-Path $PSScriptRoot -Parent
$python=Join-Path $repo '.re-deps/rotk-portable-smoke/Juiced-ROTK-Skin-Launcher/runtime/python.exe'
if(!(Test-Path $python)){throw 'The DevHub Python runtime is missing.'}
Write-Host "Open http://127.0.0.1:$Port/ in your browser. Ctrl+C stops the local server."
& $python -B (Join-Path $PSScriptRoot 'server.py') --port $Port
