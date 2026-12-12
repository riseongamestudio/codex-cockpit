param([switch]$Https)
$ErrorActionPreference = 'Stop'
$tailscaleCommand = Get-Command tailscale -ErrorAction SilentlyContinue
if (-not $tailscaleCommand) {
    throw 'Install Tailscale on the PC and phone first: https://tailscale.com/download'
}
$network = & $tailscaleCommand.Source status --json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $network.BackendState -ne 'Running') {
    throw 'Open Tailscale and sign in on this PC, then run this file again.'
}
$dns = ([string]$network.Self.DNSName).TrimEnd('.')
if ($dns -notmatch '^[a-z0-9][a-z0-9.-]+\.ts\.net$') {
    throw 'Tailscale did not return a valid private .ts.net hostname.'
}
$existing = & $tailscaleCommand.Source serve status --json | ConvertFrom-Json
$port = if ($Https) { 443 } else { 8765 }
$scheme = if ($Https) { 'https' } else { 'http' }
$authority = if ($Https) { $dns } else { "${dns}:8765" }
if ($existing.TCP.PSObject.Properties.Name -contains [string]$port) {
    $route = $existing.Web.PSObject.Properties | Where-Object { $_.Name -in @($authority, "${dns}:$port") } | Select-Object -First 1
    $destination = $route.Value.Handlers.'/'.Proxy
    if ($destination -ne 'http://127.0.0.1:8765') {
        throw 'The selected Tailscale port is already used by another app. Its configuration was left intact.'
    }
} else {
    if ($Https) {
        & $tailscaleCommand.Source serve --bg --yes --https=443 http://127.0.0.1:8765
    } else {
        & $tailscaleCommand.Source serve --bg --yes --http=8765 http://127.0.0.1:8765
    }
    if ($LASTEXITCODE -ne 0) { throw 'Tailscale Serve did not start. Review the message above.' }
}
$folder = Join-Path $env:LOCALAPPDATA 'Cockdex'
$legacyFolder = Join-Path $env:LOCALAPPDATA 'CodexPoolMonitor'
if (Test-Path -LiteralPath $legacyFolder) {
    if (Test-Path -LiteralPath $folder) { throw 'Both Cockdex and legacy data exist. Close Cockdex and resolve the data migration before changing remote access.' }
    $dataParent = [IO.Path]::GetFullPath($env:LOCALAPPDATA).TrimEnd('\')
    foreach ($migrationPath in @($legacyFolder, $folder)) {
        if ((Split-Path -Parent ([IO.Path]::GetFullPath($migrationPath))).TrimEnd('\') -ine $dataParent) { throw 'Unexpected Cockdex migration target.' }
    }
    Move-Item -LiteralPath $legacyFolder -Destination $folder -ErrorAction Stop
}
New-Item -ItemType Directory -Path $folder -Force | Out-Null
$file = Join-Path $folder 'remote-access.json'
$hosts = @($authority, "${dns}:$port")
if (Test-Path -LiteralPath $file) {
    $previous = Get-Content -LiteralPath $file -Raw | ConvertFrom-Json
    $hosts += @($previous.allowed_proxy_hosts)
}
$settings = @{ allowed_proxy_hosts = @($hosts | Where-Object { $_ } | Sort-Object -Unique) }
$temporary = Join-Path $folder ('remote-access.' + [Guid]::NewGuid().ToString('N') + '.tmp')
[IO.File]::WriteAllText($temporary, ($settings | ConvertTo-Json), [Text.UTF8Encoding]::new($false))
Move-Item -LiteralPath $temporary -Destination $file -Force
Write-Host ''
Write-Host "Phone URL: ${scheme}://$authority/"
Write-Host 'Restart the Cockdex backend once if it was already running.'
Write-Host 'Install the Android APK. On the same Wi-Fi choose your PC, or enter this URL remotely.'
Write-Host 'Request a connection on the phone, then approve it once on the PC.'
Write-Host 'This route is private to your Tailscale network. No public Funnel was created.'
