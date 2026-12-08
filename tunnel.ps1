# Public HTTPS for the collector without an account or a card.
# Requires: bin\cloudflared.exe  (cloudflared-windows-amd64.exe from the release page)
# Requires: the panel already listening on 127.0.0.1:8080.
#
#   powershell -ExecutionPolicy Bypass -File tunnel.ps1
#
# Writes the trycloudflare URL to data\c2_url.txt and into .env (C2_PUBLIC_URL).
# The URL lives as long as this process does; restart it to get a new one.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$cf = Join-Path $root 'bin\cloudflared.exe'
$log = Join-Path $root 'data\tunnel.log'
$envFile = Join-Path $root '.env'
$urlFile = Join-Path $root 'data\c2_url.txt'

if (-not (Test-Path $cf)) { throw "missing $cf" }
New-Item -ItemType Directory -Force -Path (Split-Path $log) | Out-Null
if (Test-Path $log) { Remove-Item $log -Force }

$p = Start-Process -FilePath $cf `
    -ArgumentList 'tunnel', '--no-autoupdate', '--url', 'http://127.0.0.1:8080' `
    -RedirectStandardError $log -RedirectStandardOutput ($log + '.out') `
    -NoNewWindow -PassThru

$deadline = (Get-Date).AddSeconds(60)
$url = $null
while ((Get-Date) -lt $deadline -and -not $url) {
    Start-Sleep -Milliseconds 400
    if (Test-Path $log) {
        $hit = Select-String -Path $log -Pattern 'https://[a-z0-9-]+\.trycloudflare\.com' -AllMatches |
               Select-Object -First 1
        if ($hit) { $url = $hit.Matches[0].Value }
    }
    if ($p.HasExited) { throw "cloudflared exited, see $log" }
}

if (-not $url) { Stop-Process -Id $p.Id -Force; throw "no URL within 60s, see $log" }

Set-Content -Path $urlFile -Value $url -Encoding ascii
Write-Host "C2_PUBLIC_URL = $url"

# .env is latin1 with non-UTF8 comments: read and write with 28591 to keep bytes intact.
if (Test-Path $envFile) {
    $latin1 = [System.Text.Encoding]::GetEncoding(28591)
    $text = [System.IO.File]::ReadAllText($envFile, $latin1)
    if ($text -match '(?m)^\s*C2_PUBLIC_URL\s*=') {
        $text = [regex]::Replace($text, '(?m)^\s*C2_PUBLIC_URL\s*=.*$', "C2_PUBLIC_URL=$url")
    } else {
        $text = $text.TrimEnd() + "`nC2_PUBLIC_URL=$url`n"
    }
    [System.IO.File]::WriteAllText($envFile, $text, $latin1)
    Write-Host "C2_PUBLIC_URL written to .env - restart the panel (start.bat)"
}

Write-Host "health:"
try { (Invoke-WebRequest -Uri "$url/health" -TimeoutSec 25).Content } catch { "  not answering yet: $($_.Exception.Message)" }

Write-Host "tunnel up, pid $($p.Id). Ctrl+C to close."
Wait-Process -Id $p.Id
