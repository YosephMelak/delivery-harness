# Start the Front Door MCP server and expose it over HTTPS via ngrok.
# Usage: .\scripts\start_live_tunnel.ps1
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$PythonExe = Join-Path $RepoRoot ".venv\Scripts\python.exe"

Write-Host "Starting Front Door MCP server on port 8080..."
$srv = Start-Process -FilePath $PythonExe -ArgumentList "-m", "harness.front_door" -WorkingDirectory $RepoRoot -PassThru
$ng = Start-Process -FilePath "ngrok" -ArgumentList "http", "8080" -PassThru

try {
    $httpsUrl = $null
    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep -Milliseconds 500
        try {
            $tunnels = Invoke-RestMethod -Uri "http://127.0.0.1:4040/api/tunnels" -TimeoutSec 2
            $t = $tunnels.tunnels | Where-Object { $_.public_url -like "https://*" } | Select-Object -First 1
            if ($t) { $httpsUrl = $t.public_url; break }
        } catch {}
    }
    if ($httpsUrl) {
        Write-Host ""
        Write-Host "Front Door HTTPS URL (register in Sim Hours): $httpsUrl/mcp" -ForegroundColor Green
        Write-Host "Press Enter to stop both server and ngrok..."
        Read-Host | Out-Null
    } else {
        Write-Warning "Could not read ngrok HTTPS URL from http://127.0.0.1:4040/api/tunnels."
        Read-Host | Out-Null
    }
} finally {
    if ($ng -and -not $ng.HasExited) { Stop-Process -Id $ng.Id -Force }
    if ($srv -and -not $srv.HasExited) { Stop-Process -Id $srv.Id -Force }
}
