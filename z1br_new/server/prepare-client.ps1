param(
  [string]$Source = 'E:\Program Files (x86)\Steam\steamapps\common\H1Z1',
  [string]$Destination = 'E:\Z1BR-Local',
  [string]$Shim = 'C:\Users\Scott\Projects\rotk-launcher\resources\patches\steam_api64.dll',
  [switch]$UseSourceAssets
)
$ErrorActionPreference = 'Stop'
$sourcePath = (Resolve-Path -LiteralPath $Source).Path.TrimEnd('\')
$destinationPath = [IO.Path]::GetFullPath($Destination).TrimEnd('\')
if ($destinationPath -eq $sourcePath -or $destinationPath.StartsWith($sourcePath + '\',[StringComparison]::OrdinalIgnoreCase)) {
  throw 'The test copy must be separate from the source installation.'
}
if (Test-Path -LiteralPath $destinationPath) { throw 'Destination already exists; refusing to overwrite an existing installation.' }
$expected = 'DBFEDF0579BC2B473E638E4C28AFF5EC59D4484EBA8C5C007D813FD3D6D15B68'
if ((Get-FileHash -LiteralPath $Shim -Algorithm SHA256).Hash -ne $expected) { throw 'Unexpected Steam shim checksum.' }
New-Item -ItemType Directory -Path $destinationPath | Out-Null
$copyArguments = @($sourcePath, $destinationPath, '/E', '/COPY:DAT', '/DCOPY:DAT', '/R:1', '/W:1', '/XJ', '/NFL', '/NDL', '/NJH', '/NP')
if ($UseSourceAssets) { $copyArguments += @('/XD', (Join-Path $sourcePath 'Resources\Assets')) }
& robocopy @copyArguments
if ($LASTEXITCODE -ge 8) { throw "Client copy failed: robocopy exit $LASTEXITCODE" }
Copy-Item -LiteralPath (Join-Path $destinationPath 'steam_api64.dll') -Destination (Join-Path $destinationPath 'steam_api64.original.dll')
Copy-Item -LiteralPath $Shim -Destination (Join-Path $destinationPath 'steam_api64.dll') -Force
$configPath = Join-Path $destinationPath 'ClientConfig.ini'
Copy-Item -LiteralPath $configPath -Destination (Join-Path $destinationPath 'ClientConfig.before-local.ini')
$config = Get-Content -LiteralPath $configPath -Raw
if ($UseSourceAssets) {
  $assetPath = Join-Path $sourcePath 'Resources\Assets'
  $config = $config -replace '(?im)^PackFileDir=.*$', ('PackFileDir=' + $assetPath)
}
$config = $config -replace '(?im)^Server=.*$', 'Server=127.0.0.1:1115'
$config = $config -replace '(?im)^SteamGatewayUrl=.*$', 'SteamGatewayUrl=http://127.0.0.1:8090/rest/auth/session/create'
$config = $config -replace '(?im)^SoeAuthTicketUrl=.*$', 'SoeAuthTicketUrl=http://127.0.0.1:8090/rest/client/session/create'
$config = $config -replace '(?im)^(motd_uri|cb_uri|eula_uri)=.*$', '$1=http://127.0.0.1:8090/'
$config = $config -replace '(?im)^Url=https://lpj[^\r\n]*', 'Url=http://127.0.0.1:8090/h1z1xx/live/'
$config = $config -replace '(?im)^Address=recap[^\r\n]*', 'Address=127.0.0.1:15081'
$config = $config -replace '(?im)^BaseURI=.*$', 'BaseURI=127.0.0.1'
$config = $config -replace '(?im)^AutoInitializeSystemSupport=.*$', 'AutoInitializeSystemSupport=0'
Set-Content -LiteralPath $configPath -Value $config -Encoding ascii -NoNewline
Set-Content -LiteralPath (Join-Path $destinationPath '.z1br-local-copy') -Value 'Isolated Z1BR development client; gameplay support is not yet implemented.'
Write-Output "Prepared isolated client: $destinationPath"
