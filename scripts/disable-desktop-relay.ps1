$ErrorActionPreference = 'Stop'
$relayFolder = Join-Path $env:LOCALAPPDATA 'CodexCockpit\desktop-relay'
$helperPath = Join-Path $relayFolder 'CodexDesktopRelay.exe'
$backupPath = Join-Path $relayFolder 'activation-backup.json'
$previous = if (Test-Path -LiteralPath $backupPath) { Get-Content -LiteralPath $backupPath -Raw | ConvertFrom-Json } else { $null }
$current = [Environment]::GetEnvironmentVariable('CODEX_CLI_PATH', 'User')
if ($current -and $current -ne $helperPath) { throw 'CODEX_CLI_PATH has changed. Review the current setting before restoring it.' }
[Environment]::SetEnvironmentVariable('CODEX_CLI_PATH', $(if ($previous) { $previous.previousCliPath } else { $null }), 'User')
$reviewPath = Join-Path $relayFolder 'review.json'
if (Test-Path -LiteralPath $reviewPath) {
    $review = Get-Content -LiteralPath $reviewPath -Raw | ConvertFrom-Json
    $review.enabled = $false
    [IO.File]::WriteAllText($reviewPath, ($review | ConvertTo-Json -Depth 12), [Text.UTF8Encoding]::new($false))
}
Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; public static class CockpitEnvironment { [DllImport("user32.dll", CharSet=CharSet.Unicode, SetLastError=true)] public static extern IntPtr SendMessageTimeout(IntPtr window, uint message, UIntPtr wParam, string text, uint flags, uint timeout, out UIntPtr result); }'
$environmentResult = [UIntPtr]::Zero
[void][CockpitEnvironment]::SendMessageTimeout([IntPtr]0xffff, 0x1a, [UIntPtr]::Zero, 'Environment', 2, 3000, [ref]$environmentResult)
Write-Host 'Desktop relay disabled for future launches. Quit and reopen Codex when convenient; no running process was stopped.'
