# Starts the panel with the right C2 address.
#
#   .\start.ps1                                    # use whatever is in .env
#   .\start.ps1 -C2 https://xxxx.free.pinggy.link   # new tunnel URL -> .env + restart
#
# The SSH tunnel itself must already be running:
#   ssh -p 443 -R0:127.0.0.1:8080 a.pinggy.io

param(
    [string]$C2 = ""
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$envFile = Join-Path $root ".env"

if ($C2) {
    # Byte-preserving edit: the .env has non-UTF8 comments and must not be re-encoded.
    $latin = [System.Text.Encoding]::GetEncoding(28591)
    $text = [System.IO.File]::ReadAllText($envFile, $latin)
    $text = [regex]::Replace($text, 'C2_PUBLIC_URL=[^\r\n]*', "C2_PUBLIC_URL=$($C2.TrimEnd('/'))")
    [System.IO.File]::WriteAllText($envFile, $text, $latin)
    Write-Host "C2_PUBLIC_URL -> $C2"
}

Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
    Where-Object { $_.CommandLine -match '-m bot' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }

Start-Sleep -Seconds 1
Start-Process python -ArgumentList '-m', 'bot' -WorkingDirectory $root -WindowStyle Hidden

# aiogram needs a few seconds to bind the collector port; retry instead of one shot.
$health = $null
for ($i = 0; $i -lt 20 -and -not $health; $i++) {
    Start-Sleep -Seconds 1
    try {
        $health = Invoke-WebRequest -Uri "http://127.0.0.1:8080/health" -UseBasicParsing -TimeoutSec 2
    } catch { }
}
if ($health) {
    Write-Host "bot:    $($health.Content)"
} else {
    Write-Host "bot:    NOT listening on 8080 - check the bot window / logs"
}

$c2 = ([regex]::Match([System.IO.File]::ReadAllText($envFile, [System.Text.Encoding]::GetEncoding(28591)),
    'C2_PUBLIC_URL=([^\r\n]*)')).Groups[1].Value
try {
    $r = Invoke-WebRequest -Uri "$c2/health" -Headers @{ "X-Pinggy-No-Screen" = "true" } `
        -UseBasicParsing -TimeoutSec 10
    Write-Host "tunnel: $c2 -> $($r.Content)"
} catch {
    Write-Host "tunnel: $c2 NOT responding - check the SSH tunnel and its URL"
}
