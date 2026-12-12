# Called by Codex's PermissionRequest hook. Empty output leaves the native dialog in charge.
param([ValidateRange(1, 65535)][int]$Port = 8765)
$ErrorActionPreference = 'Stop'
$client = $null
$response = $null
$content = $null
$dataFolder = Join-Path $env:LOCALAPPDATA 'Cockdex'
$legacyDataFolder = Join-Path $env:LOCALAPPDATA 'CodexPoolMonitor'
# Read-only bridge for an older backend still running during an in-place update.
if (-not [IO.Directory]::Exists($dataFolder) -and [IO.Directory]::Exists($legacyDataFolder)) { $dataFolder = $legacyDataFolder }
function Write-CockdexHookDiagnostic([string]$Stage, [int]$HttpStatus = 0) {
    try {
        $diagnosticFolder = $dataFolder
        if (-not [IO.Directory]::Exists($diagnosticFolder)) { return }
        $diagnosticPath = Join-Path $diagnosticFolder 'hook-diagnostics.jsonl'
        if ([IO.File]::Exists($diagnosticPath) -and (Get-Item -LiteralPath $diagnosticPath).Length -gt 64KB) {
            [IO.File]::WriteAllText($diagnosticPath, '', [Text.UTF8Encoding]::new($false))
        }
        $record = @{ at = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds(); stage = $Stage; http_status = $HttpStatus }
        if ($event.session_id -match '^[a-fA-F0-9-]{36}$') { $record.thread_id = $event.session_id }
        if ($event.tool_name -match '^[a-zA-Z0-9_:.]{1,512}$') { $record.tool_name = $event.tool_name }
        [IO.File]::AppendAllText($diagnosticPath, (($record | ConvertTo-Json -Compress) + [Environment]::NewLine), [Text.UTF8Encoding]::new($false))
    } catch {
        # Diagnostics never affect the native permission decision.
    }
}
try {
    Write-CockdexHookDiagnostic 'started'
    [Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
    $request = [Console]::In.ReadToEnd()
    if ([Text.Encoding]::UTF8.GetByteCount($request) -gt 128KB) { return }
    $event = ConvertFrom-Json -InputObject $request
    Write-CockdexHookDiagnostic 'input_read'
    if ($event.hook_event_name -ne 'PermissionRequest') { return }

    $keyPath = Join-Path $dataFolder 'desktop-permission-hook.key'
    if ((Get-Item -LiteralPath $keyPath).Length -ne 64) { return }
    $key = [IO.File]::ReadAllText($keyPath)
    if ($key -cnotmatch '^[0-9a-f]{64}$') { return }

    Add-Type -AssemblyName System.Net.Http
    $handler = [Net.Http.HttpClientHandler]::new()
    $handler.UseProxy = $false
    $handler.AllowAutoRedirect = $false
    $client = [Net.Http.HttpClient]::new($handler)
    $client.Timeout = [TimeSpan]::FromSeconds(79)
    $origin = "http://127.0.0.1:$Port"
    $client.DefaultRequestHeaders.Add('Origin', $origin)
    $client.DefaultRequestHeaders.Add('X-Cockdex-Hook', $key)
    $content = [Net.Http.StringContent]::new($request, [Text.Encoding]::UTF8, 'application/json')
    $response = $client.PostAsync("$origin/api/control/desktop-permission-hook", $content).GetAwaiter().GetResult()
    Write-CockdexHookDiagnostic 'http_completed' ([int]$response.StatusCode)
    if (!$response.IsSuccessStatusCode) { return }
    $result = $response.Content.ReadAsStringAsync().GetAwaiter().GetResult() | ConvertFrom-Json
    if ($result.decision -ceq 'accept') {
        Write-CockdexHookDiagnostic 'accepted'
        '{"hookSpecificOutput":{"hookEventName":"PermissionRequest","decision":{"behavior":"allow"}}}'
    } elseif ($result.decision -ceq 'decline') {
        Write-CockdexHookDiagnostic 'declined'
        '{"hookSpecificOutput":{"hookEventName":"PermissionRequest","decision":{"behavior":"deny","message":"Declined by the user in Cockdex."}}}'
    } else { Write-CockdexHookDiagnostic 'deferred' }
} catch {
    Write-CockdexHookDiagnostic 'failed'
    # Missing service, expiration, invalid data and connection loss all defer.
} finally {
    if ($response) { $response.Dispose() }
    if ($content) { $content.Dispose() }
    if ($client) { $client.Dispose() }
}
